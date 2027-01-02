"""Private GTK 3 main loop for the BloodOS Linux shell's WebKitGTK children."""

import ctypes
import json
import os
import re
import secrets
import socket
import sys
import time
from urllib.parse import urlsplit

# An X11 child can be attached to a Blood XCB shell, including Xwayland.
# Native Wayland windows do not have an XID and must fail before spawning.
os.environ["GDK_BACKEND"] = "x11"
os.environ["GDK_SCALE"] = "1"  # Placement coordinates are physical X11 pixels.

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, GdkX11, GLib, Gtk, WebKit2 as WebKit


CTRL, SHIFT, ALT = (Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.MOD1_MASK)
SHORTCUTS = {
    (0, Gdk.KEY_F11): "f11", (0, Gdk.KEY_F6): "f6", (SHIFT, Gdk.KEY_F6): "shift-f6",
    (CTRL, Gdk.KEY_Tab): "cycle", (CTRL | SHIFT, Gdk.KEY_Tab): "cycle-back",
    (CTRL, Gdk.KEY_l): "location", (CTRL, Gdk.KEY_w): "close",
    (CTRL, Gdk.KEY_n): "chat", (CTRL, Gdk.KEY_o): "editor", (CTRL, Gdk.KEY_t): "browser",
    (CTRL | SHIFT, Gdk.KEY_t): "terminal", (CTRL | SHIFT, Gdk.KEY_p): "palette",
    (CTRL | SHIFT, Gdk.KEY_k): "switcher", (CTRL | SHIFT, Gdk.KEY_f): "text-search",
    (CTRL | SHIFT, Gdk.KEY_b): "sidebar",
    (CTRL, Gdk.KEY_q): "quit", (CTRL | SHIFT, Gdk.KEY_q): "quit",
}
HISTORY_KEYS = {
    (ALT, Gdk.KEY_Left): "back", (ALT, Gdk.KEY_Right): "forward",
    (CTRL, Gdk.KEY_r): "reload", (0, Gdk.KEY_F5): "reload",
}


# GTK keeps the popup as a toplevel so its frame clock survives relocation.
# Reparent only the underlying X11 child through GTK's own display connection.
x11 = ctypes.CDLL("libX11.so.6")
gdk = ctypes.CDLL("libgdk-3.so.0")
gdk.gdk_x11_get_default_xdisplay.restype = ctypes.c_void_p
x11.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
x11.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
x11.XReparentWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                              ctypes.c_int, ctypes.c_int]
x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]


class XExposeEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int),
        ("height", ctypes.c_int), ("count", ctypes.c_int),
    ]


def request_repaint(parent):
    # Blood 0.0.20 waits on X11 while idle. Wake it once after queuing
    # the shortcut without changing focus or clearing the parent's pixels.
    display = parent.get_display()
    raw = (ctypes.c_long * 24)()  # Xlib's XEvent union
    expose = XExposeEvent.from_buffer(raw)
    expose.type, expose.window = 12, parent.get_xid()  # Expose
    expose.width = expose.height = 1
    display.error_trap_push()
    x11.XSendEvent(gdk.gdk_x11_get_default_xdisplay(), expose.window, False,
                   1 << 15, ctypes.byref(raw))  # ExposureMask
    display.flush()
    display.error_trap_pop_ignored()


def foreign_window(xid):
    display = Gdk.Display.get_default()
    if display is None:
        sys.exit("Missing X11 display")
    try:
        return GdkX11.X11Window.foreign_new_for_display(display, xid)
    except TypeError:
        # PyGObject can raise for a NULL result when the window has closed.
        return None


def reparent(window, parent, x, y):
    x11.XReparentWindow(gdk.gdk_x11_get_default_xdisplay(), window.get_xid(), parent.get_xid(), x, y)


def origin(url):
    """Conservative URL subset. Recheck the engine's committed location too."""
    if not isinstance(url, str) or len(url) > 8192 or re.search(r"[\x00-\x20\\\x7f]", url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if not host or parts.username is not None or not host.isascii() or port == 0:
        return None
    if host != "::1" and not re.fullmatch(r"[a-z0-9._-]+", host):
        return None
    if parts.scheme != "https" and not (
        parts.scheme == "http" and host in ("localhost", "127.0.0.1", "::1")
    ):
        return None
    if host == "::1":
        host = "[::1]"
    if port == (443 if parts.scheme == "https" else 80):
        port = None
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


# Executed only in a named, isolated script world. No web content can invoke
# the shell, provide script source or access this map. The agent gets a narrow
# set of actions, never a CSS selector or a JavaScript evaluation endpoint.
SCRIPT = r"""
(args => {
  const err = error => JSON.stringify({error});
  const ok = result => JSON.stringify({result});
  if (location.origin !== args.origin) return err('access_denied');
  const visible = el => {
    if (!el.isConnected || el.closest('[hidden],[inert],[aria-hidden=true]')) return false;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty:true,visibilityProperty:true}))
      return false;
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return s.visibility === 'visible' && s.display !== 'none' && s.opacity !== '0'
      && r.width > 0 && r.height > 0 && r.left < innerWidth && r.right > 0
      && r.top < innerHeight && r.bottom > 0;
  };
  const secret = el => el.type === 'password' || el.type === 'hidden'
    || /password|one-time-code|cc-|secret|token/i.test(el.autocomplete+' '+el.name);
  const label = el => String(el.getAttribute('aria-label') || el.labels?.[0]?.innerText
    || (el.matches('button,a') ? el.innerText : '') || el.placeholder || el.title || '').trim().slice(0,128);
  const signature = el => [el.tagName,el.type,el.name,label(el),el.getAttribute('href')];
  if (args.op === 'observe') {
    const refs = new Map(), controls = [];
    globalThis.bloodosRefs = {generation:args.generation, document:args.document, refs};
    let scanned = 0;
    for (const el of document.querySelectorAll('input,textarea,button,a[href],select')) {
      if (++scanned > 4096) break;
      if (!visible(el) || secret(el)) continue;
      const ref = args.nonce + '-' + controls.length;
      const role = el.matches('a') ? 'link' : el.matches('button') ? 'button'
        : el.matches('textarea') || ['text','search','email','url','tel'].includes(el.type)
          ? 'textbox' : el.type;
      refs.set(ref,{el, sig:JSON.stringify(signature(el))});
      controls.push({ref,role,name:label(el),enabled:!el.matches(':disabled,[aria-disabled=true]')});
      if (controls.length >= 32) break;
    }
    const chunks = [];
    const walker = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
    let len = 0, node, count = 0;
    while ((node=walker.nextNode()) && count++ < 4096 && len < 4096) {
      const el = node.parentElement;
      if (!el || el.closest('script,style,input,textarea,select,[contenteditable]') || !visible(el)) continue;
      const text = node.data.trim().slice(0,4096-len);
      if (text) { chunks.push(text); len += text.length + 1; }
    }
    return ok({text:chunks.join(' '),controls});
  }
  if (args.op === 'scroll') {
    window.scrollBy(0, (args.direction === 'up' ? -1 : 1)*innerHeight);
    return ok({top:scrollY,bottom:scrollY+innerHeight});
  }
  if (globalThis.bloodosRefs?.generation !== args.generation ||
      globalThis.bloodosRefs.document !== args.document) return err('stale');
  const old = globalThis.bloodosRefs.refs.get(args.ref);
  if (!old || !visible(old.el) || old.sig !== JSON.stringify(signature(old.el))) return err('stale');
  const el = old.el, box = el.getBoundingClientRect();
  const hit = document.elementFromPoint((Math.max(0,box.left)+Math.min(innerWidth,box.right))/2,
                                       (Math.max(0,box.top)+Math.min(innerHeight,box.bottom))/2);
  if (!hit || !el.contains(hit) || el.matches(':disabled,[aria-disabled=true]')) return err('blocked');
  if (secret(el) || el.type === 'file') return err('unsupported');
  // Conservative prompts for recognizable high-impact actions. A site may
  // implement arbitrary side effects, so this cannot infer a site's intent.
  const context = [label(el), el.name, el.id, el.getAttribute('href'),
    el.form?.getAttribute('action'), el.type === 'submit' ? el.value : ''].join(' ');
  if (/\b(delete|destroy|remove|publish|deploy|buy|purchase|checkout|pay|payment|confirm|send|transfer|sign\s*(in|up)|log\s*in|authenticate|authorize|password|passcode|otp|mfa)\b/i.test(context)
      || el.form?.querySelector('input[type=password],input[autocomplete^="cc-"]'))
    return err('sensitive');
  if (args.op === 'fill') {
    if (el.readOnly || !el.matches('textarea,input') ||
        !['text','textarea','search','email','url','tel'].includes(el.type)) return err('unsupported');
    el.value = args.text;
    el.dispatchEvent(new Event('input',{bubbles:true}));
    el.dispatchEvent(new Event('change',{bubbles:true}));
  } else if (args.op === 'click') {
    if (!el.matches('button,a[href],input[type=button],input[type=submit],input[type=checkbox],input[type=radio]'))
      return err('unsupported');
    el.click();
  } else return err('unsupported');
  return ok({dispatched:true});
})
"""


def public_https(target):
    # Reject numeric aliases, localhost, local names and ambiguous suffixes.
    if not target or not target.startswith("https://"):
        return False
    host = urlsplit(target).hostname
    labels = host.split(".")
    return (len(labels) >= 2 and labels[-1].isalpha()
            and labels[-1] not in ("local", "localhost"))


class Tab:
    def __init__(self, owner, ident, url, agent, remote):
        self.remote = remote
        self.preview = origin(url) if remote and url.startswith("http://") else None
        self.owner, self.ident = owner, ident
        self.generation = self.level = self.origin = self.pending = None
        self.paused_origin = self.navigation = self.committed = None
        self.closed = False
        self.key_target = "shell"
        self.page_keys = set()
        self.input_source = None
        self.releasing = False
        self.loading = True
        self.parent = owner.parking
        self.approved = origin(url) if agent else None
        self.failed_load = False
        self.document = 0
        self.context = WebKit.WebContext.new_ephemeral()
        self.context.set_sandbox_enabled(True)
        self.context.connect("download-started", lambda _, download: download.cancel())
        self.web = WebKit.WebView.new_with_context(self.context)
        # Keep a single isolated world alive across evaluate_javascript calls.
        world = WebKit.UserScript.new_for_world("globalThis.bloodosRefs = null",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START,
            "bloodos-view", None, None)
        self.web.get_user_content_manager().add_script(world)
        self.web.get_settings().set_enable_developer_extras(False)
        self.web.connect("load-changed", self.loaded)
        self.web.connect("load-failed", self.failed)
        self.web.connect("web-process-terminated", self.terminated)
        self.web.connect("notify::title", self.title)
        self.web.connect("notify::uri", self.location)
        # WebKit may update the URI while busy for an in-document history
        # step and then clear is-loading without a load-changed event.
        self.web.connect("notify::is-loading", self.location)
        self.history_watch = self.web.get_back_forward_list().connect("changed", self.navigation_state)
        self.web.connect("decide-policy", self.policy)
        self.web.connect("permission-request", self.deny)
        self.web.connect("show-notification", lambda *_: True)
        self.web.connect("run-file-chooser", self.cancel)
        self.web.connect("authenticate", self.cancel)
        self.web.connect("enter-fullscreen", lambda *_: True)
        self.web.connect("context-menu", lambda *_: True)
        self.web.connect("script-dialog", lambda *_: True)
        self.web.connect("button-press-event", self.pointer)
        self.web.connect("scroll-event", self.intervene)
        # Reparent before mapping. A background tab never maps a window or
        # activates a keyboard seat. Keep a real viewport for DOM layout.
        self.win = Gtk.Window(type=Gtk.WindowType.POPUP)
        # Consume shell shortcuts before GtkWindow forwards them to WebKit.
        self.win.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)
        self.win.connect("property-notify-event", self.ordered)
        self.win.connect("key-press-event", self.key)
        self.win.connect("key-release-event", self.release)
        self.win.set_focus_on_map(False)
        self.win.set_default_size(900, 600)
        self.win.add(self.web)
        self.web.show()
        self.win.realize()
        reparent(self.win.get_window(), self.parent, 0, 0)
        self.web.load_uri(url)

    def send(self, kind, data=""):
        if not self.closed:
            self.owner.send(self.ident, kind, data, self.document)

    def close(self):
        self.retire("revoked")
        self.closed = True
        self.blur()
        self.web.get_back_forward_list().disconnect(self.history_watch)
        self.web.stop_loading()
        self.win.destroy()

    def navigation_state(self, *_):
        state = dict(back=self.web.can_go_back(), forward=self.web.can_go_forward(), loading=self.loading)
        if state != self.navigation:
            self.navigation = state
            self.send("navigation", json.dumps(state))

    def location(self, view, *_):
        # WebKit also notifies provisional URIs. Publish only committed URLs,
        # plus same-document history changes after the load has finished.
        url = view.get_uri()
        if (self.loading or view.is_loading() or self.failed_load or not self.committed
                or url == self.committed or not origin(url) or origin(url) != origin(self.committed)):
            return
        self.document = secrets.randbelow((1 << 53) - 1) + 1
        self.committed = url
        self.send("url", url[:8192])

    def navigate(self, kind):
        if kind == "back" and not self.web.can_go_back():
            return
        if kind == "forward" and not self.web.can_go_forward():
            return
        self.retire("revoked")
        self.approved = None
        if kind == "back":
            self.web.go_back()
        elif kind == "forward":
            self.web.go_forward()
        else:
            self.web.reload()

    def place(self, xid, x, y, w, h, retiring=None):
        show = w > 0 and h > 0
        target = self.owner.parking
        if show:
            target = foreign_window(xid) if xid else self.owner.parent
            if not target or target.is_destroyed():
                self.send("error", "Missing target window")
                return
        window = self.win.get_window()
        if self.parent != target:
            self.blur()
            if not show:
                # Unmap the page to suspend rendering. Keep its popup under
                # the unmapped parking parent so GTK can finish redispatching
                # old WebKit key events while the page is hidden.
                self.web.unmap()
            reparent(window, target, x, y)
            self.parent = target
            if show and self.win.get_visible() and not self.web.get_mapped():
                self.web.map()
        if show:
            self.win.resize(w, h)
            self.win.move(x, y)
            if not self.win.get_visible():
                self.win.show()
                self.keyboard(False)
            window.move_resize(x, y, w, h)
        # Release the old parent only after the X server completed the move.
        window.get_display().sync()
        if retiring is not None:
            self.send("parked", retiring)
        else:
            self.send("placed", str(target.get_xid()) if show else "0")

    def keyboard(self, enabled):
        # With focus on a parent, X11 can still deliver keystrokes to the
        # descendant under the pointer. Opt the child out during shell input.
        win = self.win.get_window()
        keys = Gdk.EventMask.KEY_PRESS_MASK | Gdk.EventMask.KEY_RELEASE_MASK
        mask = win.get_events()
        win.set_events(mask | keys if enabled else mask & ~keys)

    def transfer_focus(self, target):
        # WM activation alone is unreliable for an embedded popup. The
        # destination can be unmapped asynchronously on workspace changes.
        screen = self.win.get_display()
        screen.error_trap_push()
        x11.XSetInputFocus(gdk.gdk_x11_get_default_xdisplay(), target.get_xid(), 2, Gdk.CURRENT_TIME)
        screen.sync()
        screen.error_trap_pop_ignored()

    def blur(self):
        picker = self.key_target == "picker"
        self.key_target = "shell"
        self.page_keys.clear()
        if self.parent == self.owner.parking or not self.win.get_visible() or self.parent.is_destroyed():
            return
        self.keyboard(False)
        current, revert = ctypes.c_ulong(), ctypes.c_int()
        x11.XGetInputFocus(gdk.gdk_x11_get_default_xdisplay(), ctypes.byref(current), ctypes.byref(revert))
        if picker and not self.closed:
            # The socket can overtake queued X11 clicks and keys. Order the
            # handoff on our child even if focus has already moved elsewhere
            # or GTK suppresses FocusOut while the pointer is over the page.
            self.releasing = True
            self.win.get_window().set_utf8_property("_BLOODOS_INPUT", "")
        if current.value == self.win.get_window().get_xid():
            self.transfer_focus(self.parent)

    def focus(self):
        if self.key_target != "picker" and self.parent != self.owner.parking and self.win.get_visible():
            self.key_target = "page"
            self.web.grab_focus()
            self.keyboard(True)
            self.transfer_focus(self.win.get_window())

    def ordered(self, _, event):
        if self.releasing and event.atom.name() == "_BLOODOS_INPUT":
            self.releasing = False
        return False

    def blocked(self):
        return self.parent == self.owner.parking or self.key_target == "picker" or self.releasing

    def pointer(self, *_):
        if self.blocked():
            return True
        self.send("focus")
        self.intervene()
        self.focus()
        return False

    def intervene(self, *_):
        if self.blocked():
            return True
        self.approved = None
        if self.generation:
            self.retire("paused")
        return False

    def release(self, _, event):
        # A key held through a picker can be released after re-entry. Only
        # match physical presses actually sent to WebKit during this focus.
        if self.blocked() or self.key_target != "page" or event.hardware_keycode not in self.page_keys:
            return True
        self.page_keys.remove(event.hardware_keycode)
        return False

    def key(self, _, event):
        # X11 delivers presses on one GLib source. WebKit redispatches
        # unhandled presses on its own source, even after blur. Let that
        # dispatch finish or WebKit skips the first real press on re-entry.
        source = GLib.main_current_source()
        if source is not None:
            if self.input_source is None:
                self.input_source = source.get_id()
            elif source.get_id() != self.input_source:
                return False
        # Changing the X11 mask cannot recall events already queued in GTK.
        if self.blocked() or self.key_target != "page":
            return True
        key = Gdk.KEY_Tab if event.keyval == Gdk.KEY_ISO_Left_Tab else Gdk.keyval_to_lower(event.keyval)
        chord = (event.state & Gtk.accelerator_get_default_mod_mask(), key)
        if chord in SHORTCUTS:
            name = SHORTCUTS[chord]
            if name in ("palette", "editor", "switcher", "text-search"):
                # Hold X focus until the shell acknowledges with blur. No
                # intervening keystrokes may reach this page or be replayed.
                self.key_target = "picker"
                self.page_keys.clear()
                self.send("shortcut", name)
                request_repaint(self.parent)
                return True
            if name == "location":
                self.intervene()
            self.blur()
            self.send("shortcut", name)
            return True
        if chord in HISTORY_KEYS:
            self.navigate(HISTORY_KEYS[chord])
            return True
        self.page_keys.add(event.hardware_keycode)
        # GDK's is_modifier bit is unreliable for synthetic X11 events.
        if event.is_modifier or key in (Gdk.KEY_Control_L, Gdk.KEY_Control_R, Gdk.KEY_Alt_L,
                                        Gdk.KEY_Alt_R, Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            return False
        return self.intervene()

    def cancel(self, _, request):
        request.cancel()
        return True

    def deny(self, _, request):
        request.deny()
        return True

    def title(self, view, *_):
        self.send("title", (view.get_title() or "")[:160])

    def failed(self, _view, _event, _uri, _error):
        if self.failed_load or self.closed:
            return True
        self.failed_load = True
        self.loading = False
        self.navigation_state()
        self.retire("revoked")
        self.send("error", "Page failed to load")
        return True

    def terminated(self, *_):
        self.failed_load = True
        self.loading = False
        self.navigation_state()
        self.retire("revoked")
        self.send("error", "Web process stopped")

    def allows(self, target):
        # This restriction belongs to the WebView, independent of temporary
        # agent access, user takeover, explicit navigation and history.
        if self.preview:
            return target == self.preview
        return public_https(target) if self.remote else bool(target)

    def policy(self, _view, decision, kind):
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            if decision.is_mime_type_supported():
                return False
        elif kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            target = origin(action.get_request().get_uri())
            authorized = self.origin or self.approved
            history = action.get_navigation_type() == WebKit.NavigationType.BACK_FORWARD
            if self.allows(target) and (not authorized or (target == authorized and not history)):
                return False
        self.failed_load = True
        self.loading = False
        self.navigation_state()
        decision.ignore()
        self.retire("revoked")
        self.send("error", "Navigation blocked")
        return True

    def loaded(self, view, event):
        if self.closed:
            return
        if event == WebKit.LoadEvent.STARTED:
            self.page_keys.clear()
            self.loading = True
            self.failed_load = False
            self.document = secrets.randbelow((1 << 53) - 1) + 1
            self.navigation_state()
            if self.pending:
                self.reply(self.pending, error="stale")
        if event == WebKit.LoadEvent.COMMITTED:
            self.document = secrets.randbelow((1 << 53) - 1) + 1
            url = view.get_uri()
            authorized = self.origin or self.approved
            if not self.allows(origin(url)) or (authorized and origin(url) != authorized):
                self.failed_load = True
                self.retire("revoked")
                view.stop_loading()
                self.send("error", "Unexpected origin")
                return
            if self.paused_origin and origin(url) != self.paused_origin:
                self.retire("revoked")
            self.committed = url
            self.send("url", url[:8192])
        if event == WebKit.LoadEvent.FINISHED:
            self.loading = False
            # A parser script may have replaced the committed URL while
            # provisional URI notifications were suppressed.
            self.location(view)
            self.navigation_state()
            if not self.failed_load:
                self.send("loaded", origin(view.get_uri()) or "")

    def retire(self, status):
        active = self.generation or (status == "revoked" and self.paused_origin)
        if status == "paused":
            self.paused_origin = self.origin or self.paused_origin
        else:
            self.paused_origin = None
        self.generation = self.level = self.origin = None
        if self.pending:
            self.reply(self.pending, error=status)
        if active:
            self.send(status)

    def grant(self, data):
        grant = json.loads(data)
        target = grant.get("origin")
        level = grant.get("level")
        if grant.get("document") and grant["document"] != self.document:
            self.send("grant_rejected", "Page changed before approval")
            return
        if (self.loading or self.web.is_loading() or self.failed_load or level not in ("read", "control")
                or not target or target != origin(self.committed) or target != origin(self.web.get_uri())):
            self.send("grant_rejected", "Grant requires a matching, loaded origin")
            return
        self.paused_origin = None
        self.retire("revoked")
        self.origin, self.level = target, level
        self.generation = secrets.token_hex(16)
        self.send("granted", self.generation)

    def reply(self, request, result=None, error=None):
        value = {"request": request.get("request"), "ok": not error}
        value.update({"error": error} if error else {"result": result})
        self.send("reply", json.dumps(value, ensure_ascii=False))
        if self.pending is request:
            self.pending = None

    def action(self, data):
        request = json.loads(data)
        op = request.get("op")
        if not self.generation or self.generation != request.get("generation"):
            return self.reply(request, error="access_denied")
        if request.get("document") and request["document"] != self.document:
            return self.reply(request, error="stale")
        if self.pending or self.loading or self.web.is_loading():
            return self.reply(request, error="busy")
        if op not in ("observe", "wait", "fill", "click", "scroll"):
            return self.reply(request, error="unsupported")
        if op not in ("observe", "wait") and self.level != "control":
            return self.reply(request, error="access_denied")
        if op in ("fill", "click") and not isinstance(request.get("ref"), str):
            return self.reply(request, error="stale")
        if op == "scroll" and request.get("direction") not in ("up", "down"):
            return self.reply(request, error="unsupported")
        if op in ("fill", "wait"):
            text = request.get("text")
            if not isinstance(text, str) or len(text) > 4096:
                return self.reply(request, error="unsupported")
        self.pending = request
        self.evaluate(request, self.document, time.monotonic() + 5)

    def evaluate(self, request, document, deadline):
        if self.pending is not request:
            return False
        if document != self.document or origin(self.web.get_uri()) != self.origin:
            self.reply(request, error="stale")
            return False
        args = dict(request, origin=self.origin, document=document, nonce=secrets.token_hex(12))
        if request["op"] == "wait":
            args["op"] = "observe"
        script = SCRIPT + "(" + json.dumps(args) + ")"
        self.web.evaluate_javascript(script, -1, "bloodos-view", None, None,
                                     self.evaluated, (request, document, deadline))
        return False

    def evaluated(self, view, res, args):
        request, document, deadline = args
        if self.pending is not request:
            return
        if document != self.document or origin(view.get_uri()) != self.origin:
            return self.reply(request, error="stale")
        try:
            value = json.loads(view.evaluate_javascript_finish(res).to_string())
        except (GLib.Error, ValueError):
            return self.reply(request, error="unsupported")
        if request["op"] == "wait" and "result" in value and request["text"] not in value["result"]["text"]:
            if time.monotonic() >= deadline:
                return self.reply(request, error="timeout")
            GLib.timeout_add(100, self.evaluate, request, document, deadline)
            return
        self.reply(request, **value)
        if value.get("error") == "sensitive":
            self.retire("paused")


class Browser:
    def __init__(self, child_socket, parent):
        self.sock, self.parent, self.tabs = child_socket, parent, {}
        self.commands = self.idle_timer = 0
        self.staging = Gtk.Window(type=Gtk.WindowType.POPUP)
        self.staging.realize()
        self.parking = self.staging.get_window()
        GLib.io_add_watch(self.sock.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.receive)

    def send(self, ident, kind, data="", document=0):
        message = json.dumps(dict(id=ident, kind=kind, data=data, document=document), ensure_ascii=False).encode()
        if len(message) > 65536:
            return self.send(ident, "error", "Oversized WebView reply")
        self.write(message)

    def write(self, message):
        try:
            self.sock.send(message, socket.MSG_DONTWAIT)
        except OSError:
            Gtk.main_quit()

    def idle(self):
        # Send an offer to retire. Only the shell knows if it has queued
        # another command in the meantime, so the helper stays responsive.
        self.idle_timer = 0
        if not self.tabs:
            self.write(f"@idle/{self.commands}".encode())
        return False

    def receive(self, *_):
        packet = self.sock.recv(65536)
        if not packet:
            Gtk.main_quit()
            return False
        self.commands += 1
        if self.idle_timer:
            GLib.source_remove(self.idle_timer)
            self.idle_timer = 0
        ident = 0
        creating = False
        try:
            message = json.loads(packet)
            ident, kind, data = message["id"], message["kind"], message["data"]
            tab = self.tabs.get(ident)
            if kind in ("open", "open_for_agent", "open_remote", "open_remote_for_agent"):
                remote = kind.startswith("open_remote")
                agent = kind.endswith("_for_agent")
                target = origin(data)
                if not target:
                    self.send(ident, "open_rejected", "Use an HTTPS or loopback HTTP address")
                elif remote and not (public_https(target) or urlsplit(target).hostname == "127.0.0.1"
                                     and target.startswith("http://")):
                    self.send(ident, "open_rejected", "Remote destination blocked")
                elif tab and (remote != tab.remote or not tab.allows(target)):
                    self.send(ident, "open_rejected", "Browser context mismatch")
                elif tab and agent:
                    self.send(ident, "open_rejected", "Duplicate tab")
                elif tab:
                    tab.retire("revoked")
                    tab.approved = None
                    tab.web.load_uri(data)
                else:
                    creating = True
                    self.tabs[ident] = Tab(self, ident, data, agent, remote)
                    creating = False
                    # Confirm placement is safe even if the load stalls.
                    self.tabs[ident].navigation_state()
            elif kind in ("close", "invalidate"):
                if tab:
                    tab.close()
                    del self.tabs[ident]
                if kind == "invalidate":
                    self.send(ident, "invalidated")
            elif kind == "park":
                if tab:
                    tab.place(0, 0, 0, 0, 0, data)
                else:
                    self.send(ident, "parked", data)
            elif tab and kind == "place":
                tab.place(*data)
            elif tab and kind == "focus":
                tab.focus()
            elif tab and kind == "blur":
                tab.blur()
            elif tab and kind in ("back", "forward", "reload"):
                tab.navigate(kind)
            elif tab and kind in ("pause", "revoke"):
                tab.retire("paused" if kind == "pause" else "revoked")
            elif tab and kind == "grant":
                tab.grant(data)
            elif tab and kind == "action":
                tab.action(data)
            else:
                self.send(ident, "error", "Unknown tab or operation")
        except (ValueError, KeyError, TypeError, AttributeError, GLib.Error):
            self.send(ident, "open_rejected" if creating else "error", "Invalid WebView request")
        if not self.tabs:
            self.idle_timer = GLib.timeout_add(5000, self.idle)
        return True


if __name__ == "__main__":
    # Resolve the single-window fallback once. Named placements use their own
    # destination even if this window already closed during helper startup.
    parent = foreign_window(int(sys.argv[1]))
    Browser(socket.socket(fileno=3), parent)
    Gtk.main()

"""X11 integration test. Uses the real C bridge, WebKit and a disposable loopback page."""

import ctypes as c
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import tempfile
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import GdkX11, Gtk


class Page(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/hold-key":
            self.server.waiting.set()
            self.server.resume.wait(timeout=5)
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.server.url.replace("127.0.0.1", "localhost") + "/blocked")
            self.end_headers()
            return
        if self.path == "/blocked":
            self.server.redirected = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        if self.path == "/login?code=private":
            # Clean up the callback URL during parsing, before load finishes.
            self.wfile.write(b"<script>history.replaceState(null, '', '/signed-in')</script>")
        self.wfile.write(b"""<title>Import</title>
          <textarea aria-label="CSV" id="csv"></textarea>
          <button onclick="document.getElementById('state').innerText=
            document.getElementById('csv').value.split('\\n').length + ' rows ready'">Preview</button>
          <button onclick="document.body.innerText='Deleted'">Delete</button>
          <input type="password" value="sensitive" placeholder="secret">
          <input type="hidden" value="sensitive">
          <div id="state">Waiting</div><div id="keys"></div>
          <script>
            const delayed = new Set(["Shift", "s"]);
            addEventListener("keydown", e => {
              if (delayed.delete(e.key)) {
                const request = new XMLHttpRequest();
                request.open("GET", "/hold-key", false);
                request.send();
                const report = () => document.title = e.key + " " + document.visibilityState;
                if (e.key === "Shift" && !document.hidden)
                  document.addEventListener("visibilitychange", report, {once:true});
                else
                  setTimeout(report);
                return;
              }
              if (!["Control", "Shift", "Alt"].includes(e.key)) {
                document.getElementById("keys").textContent += "[" + e.key + "]";
                e.preventDefault();
              }
            }, true);
            addEventListener("keyup", e => {
              if (["m", "i", "Enter", "a", "z"].includes(e.key))
                document.getElementById("keys").textContent += "[up " + e.key + "]";
            }, true);
          </script>""")


def window(title, x):
    host = Gtk.Window()
    host.set_title(title)
    host.set_default_size(620, 480)
    host.move(x, 0)
    host.show_all()
    host.get_display().sync()
    return host


def xid(win):
    return win.get_window().get_xid()


def send(kind, data="", ident=1):
    raw = json.dumps(dict(id=ident, kind=kind, data=data)).encode()
    return bridge.bos_web_send(raw, len(raw), int(kind in ("open", "open_for_agent", "open_remote", "open_remote_for_agent")))


navigation = {}
locations = {}
documents = {}


def wait(kind, ident=1):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        raw = c.create_string_buffer(65536)
        if not bridge.bos_web_poll(raw, len(raw)):
            time.sleep(.01)
            continue
        event = json.loads(raw.value)
        if event["kind"] == "navigation":
            state = json.loads(event["data"])
            assert set(state) == {"back", "forward", "loading"}
            assert all(isinstance(v, bool) for v in state.values())
            navigation[event["id"]] = state
        if event["kind"] == "loaded":
            documents[event["id"]] = event["document"]
        if event["kind"] == "url":
            locations[event["id"]] = event["data"]
        if event["kind"] == kind and event["id"] == ident:
            return event["data"]
        assert event["kind"] in ("url", "title", "navigation"), event
    raise TimeoutError(kind)


def grant(level="control"):
    assert send("grant", json.dumps(dict(origin=url, level=level)))
    return wait("granted")


def action(generation, op, **args):
    assert send("action", json.dumps(dict(request="r1", op=op, generation=generation, **args)))
    reply = json.loads(wait("reply"))
    assert reply["request"] == "r1"
    return reply


def place(win):
    title = win.get_title().encode()
    assert bridge.bos_web_place_in(1, title, len(title), 20, 40, 550, 380)
    assert wait("placed") == str(xid(win))
    tree = subprocess.check_output(["xwininfo", "-children", "-id", str(xid(win))], text=True)
    match = re.search(r"(0x[0-9a-f]+).*550x380\+20\+40", tree)
    assert match, tree
    return int(match[1], 16)


def x(*command):
    return subprocess.check_output(["xdotool", *map(str, command)], text=True).strip()


def wait_focus(target):
    deadline = time.monotonic() + 2
    while int(x("getwindowfocus", "-f")) != target:
        assert time.monotonic() < deadline
        time.sleep(.01)


def focus(child):
    assert send("focus")
    wait_focus(child)


@contextmanager
def hold_helper(child):
    # Pin only this test's WebKit helper while queuing X11 and socket input.
    pid = int(x("getwindowpid", child))
    proc = Path(f"/proc/{pid}")

    def fields():
        return (proc / "stat").read_text().rsplit(")", 1)[1].split()

    started = fields()[19]
    fd = os.pidfd_open(pid)
    try:
        info = fields()
        assert info[19] == started and int(info[1]) == os.getpid()
        assert (proc / "exe").samefile("/usr/bin/python3")
        args = (proc / "cmdline").read_bytes().split(b"\0")
        assert args[1:3] == [b"-I", os.fsencode(os.environ["BLOODOS_WEB_HELPER"])]
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            deadline = time.monotonic() + 2
            while fields()[0] != "T":
                assert time.monotonic() < deadline
                time.sleep(.01)
            assert int(x("getwindowfocus", "-f")) == child
            yield
        finally:
            signal.pidfd_send_signal(fd, signal.SIGCONT)
    finally:
        os.close(fd)


def test_shortcuts(win, child):
    for key, name in (
        ("ctrl+l", "location"), ("ctrl+t", "browser"), ("ctrl+w", "close"),
        ("ctrl+shift+k", "switcher"), ("ctrl+shift+f", "text-search"),
        ("ctrl+shift+t", "terminal"), ("ctrl+shift+p", "palette"),
        ("ctrl+n", "chat"), ("ctrl+o", "editor"), ("ctrl+shift+b", "sidebar"),
        ("ctrl+Tab", "cycle"), ("ctrl+shift+Tab", "cycle-back"),
        # Under Xvfb, xdotool sends Alt with named function keys. Use keycodes.
        ("72", "f6"), ("shift+72", "shift-f6"), ("95", "f11"),
        ("ctrl+q", "quit"), ("ctrl+shift+q", "quit"),
    ):
        focus(child)
        picker = name in ("palette", "editor", "switcher", "text-search")
        if picker:
            # Force WebKit to redispatch an earlier unhandled key after
            # blur, both parked (Shift) and still visible (Ctrl+S).
            if name in ("switcher", "editor"):
                server.waiting, server.resume = threading.Event(), threading.Event()
            if name == "editor":
                try:
                    x("keydown", "ctrl", "key", "s")
                    assert server.waiting.wait(timeout=2)
                    x("key", "o")
                finally:
                    x("keyup", "ctrl")
                x("key", "--delay", "0", "m", "i", "Return")
            else:
                # A second Ctrl can have the same X timestamp as the first.
                x("key", "--delay", "0", key, "ctrl", "m", "i", "Return")
            assert wait("shortcut") == name, key
            assert int(x("getwindowfocus", "-f")) == child
            # A delayed focus command or a click must not rearm the page
            # before the desktop has routed this picker shortcut.
            assert send("focus")
            x("mousemove", "--window", child, 20, 20, "click", 1)
            assert int(x("getwindowfocus", "-f")) == child
            x("key", "m", "Return")
            assert send("blur")
        else:
            x("key", key)
            assert wait("shortcut") == name, key
        wait_focus(xid(win))
        if name == "switcher":
            assert server.waiting.wait(timeout=2)
            assert bridge.bos_web_place_in(1, b"", 0, 0, 0, 0, 0)
            assert wait("placed") == "0"
            server.resume.set()
            assert wait("title") == "Shift hidden"
            assert place(win) == child
        if name == "editor":
            server.resume.set()
            assert wait("title") == "s visible"
        if picker:
            # The first ordinary press after pointer re-entry still belongs
            # to WebKit, even if it redispatched a modifier during handoff.
            x("mousemove", "--window", child, 85, 23, "mousedown", 1, "mouseup", 1)
            wait("focus")
            wait_focus(child)
            x("key", "--delay", "0", "z")
    # Parking a page during the handoff must also release X focus.
    focus(child)
    x("key", "ctrl+o")
    assert wait("shortcut") == "editor"
    bridge.bos_web_forget(1)
    assert send("park", "3")
    assert wait("parked") == "3"
    wait_focus(xid(win))
    assert place(win) == child
    focus(child)
    x("key", "ctrl+o")
    assert wait("shortcut") == "editor"
    # Blur can overtake a click queued behind a burst of key events.
    with hold_helper(child):
        x("key", "--delay", "0", "m", "i")
        x("mousemove", "--window", child, 20, 20, "mousedown", 1, "mouseup", 1)
        assert send("blur")
    bridge.bos_web_forget(1)
    assert place(win) == child
    wait_focus(xid(win))
    focus(child)
    x("key", "ctrl+o")
    assert wait("shortcut") == "editor"
    # An immediate refocus on rejection can overtake earlier key events.
    # Hold Return across the transition, then release it over the page.
    try:
        with hold_helper(child):
            x("key", "m", "i", "keydown", "Return")
            assert send("blur")
            assert send("focus")
        # A placement acknowledgement orders the two preceding commands.
        bridge.bos_web_forget(1)
        assert place(win) == child
        wait_focus(child)
    finally:
        x("keyup", "Return")
    x("key", "ctrl+a")
    # Only the four post-handoff letters and the unreserved chord reach the page.
    g = grant("read")
    text = action(g, "wait", text="[a][up a]")["result"]["text"]
    assert text[text.index("["):] == "[z][up z]" * 4 + "[a][up a]", text
    x("key", "ctrl+l")
    wait("paused")
    assert wait("shortcut") == "location"
    assert action(g, "observe")["error"] == "access_denied"


def test_history(child):
    other = url.replace("127.0.0.1", "localhost")
    destination = other + "/login?code=private#token"
    assert send("open", destination)
    wait("revoked")
    assert wait("loaded") == other
    assert locations[1] == other + "/signed-in"
    assert navigation[1] == dict(back=True, forward=False, loading=False)
    assert send("back")
    assert wait("loaded") == url
    assert locations[1] == url + "/"
    assert navigation[1] == dict(back=False, forward=True, loading=False)
    g = grant()
    assert action(g, "back")["error"] == "unsupported"
    assert send("forward")
    wait("revoked")
    assert wait("loaded") == other
    assert action(g, "observe")["error"] == "access_denied"
    focus(child)
    x("key", "alt+Left")
    assert wait("loaded") == url
    assert action(g, "observe")["error"] == "access_denied"
    x("key", "alt+Right")
    assert wait("loaded") == other
    assert send("back")
    assert wait("loaded") == url
    g = grant()
    x("key", "ctrl+r")
    wait("revoked")
    assert wait("loaded") == url
    assert action(g, "observe")["error"] == "access_denied"
    # Invalidation drops the actual view including its old history and profile.
    g = grant()
    assert send("action", json.dumps(dict(request="mapping", op="wait", generation=g, text="later")))
    assert send("invalidate")
    bridge.bos_web_forget(1)
    assert json.loads(wait("reply"))["error"] == "revoked"
    wait("revoked")
    wait("invalidated")
    assert send("back")
    assert "Unknown tab" in wait("error")
    assert send("open", url)
    assert wait("loaded") == url
    assert navigation[1] == dict(back=False, forward=False, loading=False)
    assert action(g, "observe")["error"] == "access_denied"


def test_idle():
    # Wait until an idle notice is queued without draining it. Commands sent
    # before the shell sees the notice must leave the helper alive.
    assert send("park", "9", ident=3)
    assert wait("parked", 3) == "9"
    fd = bridge.bos_web_fd()
    assert select.select([fd], [], [], 9)[0]
    assert send("park", "10", ident=3)
    assert send("open", url, ident=4)
    assert wait("parked", 3) == "10"
    assert wait("loaded", 4) == url
    assert bridge.bos_web_fd() == fd
    assert send("close", ident=4)
    wait("idle", 0)
    assert bridge.bos_web_fd() == -1
    assert send("open", url, ident=5)
    assert wait("loaded", 5) == url
    # A live single-window fallback still works after a fresh start.
    assert bridge.bos_web_place_in(5, b"", 0, 20, 40, 550, 380)
    assert wait("placed", 5) == str(bridge.bos_web_named_parent(b"BloodOS", 7))
    assert send("close", ident=5)


def test_remote():
    # A mapped tab remains origin-bound after a user takes over, including on
    # redirects, explicit opens and history commands. The other alias reaches
    # the very same server, so the test observes any accidental request.
    assert send("open_remote", url.replace("127.0.0.1", "localhost") + "/blocked", ident=6)
    assert "blocked" in wait("open_rejected", 6)
    assert send("open_remote_for_agent", url, ident=6)
    assert wait("loaded", 6) == url
    document = documents[6]
    assert document and send("reload", ident=6)
    assert wait("loaded", 6) == url
    assert send("grant", json.dumps(dict(origin=url, level="read", document=document)), ident=6)
    assert "changed" in wait("grant_rejected", 6)
    assert send("grant", json.dumps(dict(origin=url, level="read", document=documents[6])), ident=6)
    generation = wait("granted", 6)
    assert generation
    assert send("action", json.dumps(dict(request="old", op="observe", generation=generation,
                                         document=document)), ident=6)
    assert json.loads(wait("reply", 6))["error"] == "stale"
    assert send("revoke", ident=6)
    wait("revoked", 6)
    assert send("open_remote", url + "/next", ident=6)
    assert wait("loaded", 6) == url
    assert send("back", ident=6)
    assert wait("loaded", 6) == url
    assert send("open", url + "/blocked", ident=6)
    assert "mismatch" in wait("open_rejected", 6)
    assert send("open_remote", url + "/redirect", ident=6)
    assert "blocked" in wait("error", 6)
    assert not server.redirected
    assert send("invalidate", ident=6)
    wait("invalidated", 6)
    assert send("open_remote", url, ident=6)
    assert wait("loaded", 6) == url
    assert not navigation[6]["back"] and not navigation[6]["forward"]
    assert send("close", ident=6)


def test_closed_startup_parent(closed_xid, destination):
    # Reproduce the fallback window closing between spawn and GTK startup.
    helper = os.environ["BLOODOS_WEB_HELPER"]
    launcher = Path(tmp) / "closed-parent.py"
    launcher.write_text(f"import runpy, sys\nsys.argv[1] = '{closed_xid}'\n"
                        f"runpy.run_path({helper!r}, run_name='__main__')\n")
    os.environ["BLOODOS_WEB_HELPER"] = str(launcher)
    try:
        assert send("open", url)
        assert wait("loaded") == url
        assert bridge.bos_web_place_in(1, b"", 0, 20, 40, 550, 380)
        assert wait("error") == "Missing target window"
        assert send("place", [closed_xid, 20, 40, 550, 380])
        assert wait("error") == "Missing target window"
        place(destination)
    finally:
        bridge.bos_web_shutdown()
        os.environ["BLOODOS_WEB_HELPER"] = helper


def test():
    assert not send("open", url)  # No host window.
    first, second = window("BloodOS", 0), window("BloodOS · Window 2", 630)
    assert not bridge.bos_web_place_in(1, b"", 0, 0, 0, 0, 0)
    assert bridge.bos_web_named_parent(b"BloodOS", 7) == xid(first)
    duplicate = window("BloodOS", 0)
    assert not bridge.bos_web_named_parent(b"BloodOS", 7)
    closed_xid = xid(duplicate)
    duplicate.destroy()
    duplicate.get_display().sync()
    test_closed_startup_parent(closed_xid, second)
    x("windowfocus", xid(first))
    assert send("open_for_agent", url)
    assert wait("loaded") == url
    assert navigation[1] == dict(back=False, forward=False, loading=False)
    assert action("", "observe")["error"] == "access_denied"
    assert send("grant", json.dumps(dict(origin="https://invalid", level="control")))
    assert "matching" in wait("grant_rejected")
    g = grant("read")
    assert action(g, "click", ref="invalid")["error"] == "access_denied"
    assert send("revoke")
    wait("revoked")
    g = grant()
    assert action(g, "evaluate")["error"] == "unsupported"
    result = action(g, "observe")["result"]
    assert g not in str(result) and "secret" not in str(result) and "sensitive" not in str(result)
    field, button, sensitive = result["controls"]
    assert field["name"] == "CSV" and button["name"] == "Preview"
    assert action(g, "fill", ref=field["ref"], text="a\nb")["ok"]
    assert action(g, "click", ref=button["ref"])["ok"]
    assert action(g, "wait", text="2 rows ready")["ok"]
    # A refused replacement leaves the same document, form and grant alive.
    assert send("open", "http://example.invalid/")
    assert "HTTPS" in wait("open_rejected")
    assert "2 rows ready" in action(g, "observe")["result"]["text"]
    assert int(x("getwindowfocus")) == xid(first)
    assert not bridge.bos_web_place_in(1, b"Blood", 5, 0, 0, 600, 400)
    child = place(first)
    assert place(second) == child
    first.destroy()
    assert "2 rows ready" in action(g, "observe")["result"]["text"]
    assert send("focus")
    time.sleep(.1)
    assert int(x("getwindowfocus")) == child
    assert send("action", json.dumps(dict(request="pause", op="wait", generation=g, text="later")))
    x("mousemove", "--window", child, 20, 20, "click", 1)
    wait("focus")
    assert json.loads(wait("reply"))["error"] == "paused"
    wait("paused")
    assert action(g, "observe")["error"] == "access_denied"
    assert send("blur")
    time.sleep(.1)
    assert int(x("getwindowfocus")) == xid(second)
    g = grant()
    ref = action(g, "observe")["result"]["controls"][1]["ref"]
    assert send("pause")
    wait("paused")
    g = grant()
    assert action(g, "click", ref=ref)["error"] == "stale"
    assert bridge.bos_web_place_in(1, b"", 0, 0, 0, 0, 0)
    assert wait("placed") == "0"
    assert send("park", "2")
    assert wait("parked") == "2"
    assert send("focus")
    time.sleep(.1)
    assert int(x("getwindowfocus")) == xid(second)
    third = window("BloodOS", 0)
    second.destroy()
    assert place(third) == child
    assert "2 rows ready" in action(g, "observe")["result"]["text"]
    current = action(g, "observe")["result"]["controls"]
    assert current[2]["name"] == sensitive["name"]
    assert action(g, "click", ref=current[2]["ref"])["error"] == "sensitive"
    wait("paused")
    g = grant()
    assert "2 rows ready" in action(g, "observe")["result"]["text"]
    assert send("revoke")
    wait("revoked")
    test_shortcuts(third, child)
    test_history(child)
    place(third)
    # Two live IDs separated by 32 must never spuriously invalidate one another.
    assert send("open", url, ident=33)
    assert wait("loaded", 33) == url
    assert bridge.bos_web_place_in(33, b"", 0, 0, 0, 0, 0)
    assert wait("placed", 33) == "0"
    assert bridge.bos_web_place_in(1, b"BloodOS", 7, 20, 40, 550, 380)
    assert bridge.bos_web_place_in(33, b"", 0, 0, 0, 0, 0)
    assert send("close", ident=33)
    bridge.bos_web_forget(33)
    assert send("close")
    bridge.bos_web_forget(1)
    assert send("open_for_agent", url + "/redirect", ident=2)
    assert "blocked" in wait("error", 2)
    assert not server.redirected
    assert send("close", ident=2)
    assert send("open", "file:///etc/hosts", ident=3)
    assert "HTTPS" in wait("open_rejected", 3)
    test_remote()
    test_idle()
    bridge.bos_web_shutdown()
    os.environ["BLOODOS_WEB_HELPER"] = "/no/such/helper"
    assert not send("open", url)
    os.environ["BLOODOS_WEB_HELPER"] = "/dev/null"
    assert send("open", url)
    assert "disconnected" in wait("error", 0)
    assert bridge.bos_web_fd() == -1
    del os.environ["DISPLAY"]
    assert not bridge.bos_web_parent_window()


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    os.environ["BLOODOS_WEB_HELPER"] = str(root / "bloodos-web.py")
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        library = Path(tmp) / "bridge.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                        root / "src/bridge.c", "-lxcb", "-lm", "-o", library], check=True)
        bridge = c.CDLL(str(library))
        bridge.bos_web_named_parent.argtypes = [c.c_char_p, c.c_size_t]
        bridge.bos_web_forget.argtypes = [c.c_uint64]
        bridge.bos_web_place_in.argtypes = [c.c_uint64, c.c_char_p, c.c_size_t] + [c.c_float] * 4
        bridge.bos_web_send.argtypes = [c.c_char_p, c.c_size_t, c.c_int32]
        bridge.bos_web_poll.argtypes = [c.c_char_p, c.c_size_t]
        bridge.bos_web_poll.restype = c.c_uint64
        server.redirected = False
        url = server.url = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            test()
            print("ok: WebKit actions, handoff, reparent, shortcuts, history, invalidation, idle and restart")
        finally:
            bridge.bos_web_shutdown()
            server.shutdown()

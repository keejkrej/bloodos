"""X11 integration test. Uses the real C bridge, WebKit and a disposable loopback page."""

import ctypes as c
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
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
        self.wfile.write(b"""<title>Import</title>
          <textarea aria-label="CSV" id="csv"></textarea>
          <button onclick="document.getElementById('state').innerText=
            document.getElementById('csv').value.split('\\n').length + ' rows ready'">Preview</button>
          <button onclick="document.body.innerText='Deleted'">Delete</button>
          <input type="password" value="sensitive" placeholder="secret">
          <input type="hidden" value="sensitive">
          <div id="state">Waiting</div>""")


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
    return bridge.bos_web_send(raw, len(raw), int(kind in ("open", "open_for_agent")))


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
        if event["kind"] == kind and event["id"] == ident:
            return event["data"]
        assert event["kind"] in ("url", "title"), event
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


def test():
    assert not send("open", url)  # No host window.
    first, second = window("BloodOS", 0), window("BloodOS · Window 2", 630)
    assert not bridge.bos_web_place_in(1, b"", 0, 0, 0, 0, 0)
    assert bridge.bos_web_named_parent(b"BloodOS", 7) == xid(first)
    duplicate = window("BloodOS", 0)
    assert not bridge.bos_web_named_parent(b"BloodOS", 7)
    duplicate.destroy()
    duplicate.get_display().sync()
    x("windowfocus", xid(first))
    assert send("open_for_agent", url)
    assert wait("loaded") == url
    assert action("", "observe")["error"] == "access_denied"
    assert send("grant", json.dumps(dict(origin="https://invalid", level="control")))
    assert "matching" in wait("error")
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
    assert send("open", url.replace("127.0.0.1", "localhost"))
    wait("revoked")
    assert wait("loaded") == url.replace("127.0.0.1", "localhost")
    assert action(g, "observe")["error"] == "access_denied"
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
    assert "HTTPS" in wait("error", 3)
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
            print("ok: WebKit background actions, handoff, reparent, origin, unavailable helper")
        finally:
            bridge.bos_web_shutdown()
            server.shutdown()

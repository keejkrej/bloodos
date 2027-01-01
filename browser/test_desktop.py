"""Private-X11 smoke for a real desktop, real WebKit and synthetic SSH events."""

from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tempfile
import threading
import time

from PIL import ImageGrab

BLOCKED = "http://example.invalid/"


# The relay test covers SSH setup separately. Listen on the logical port as
# well as the two forwarded ports so a device-local fallback is observable.
RELAY = """
import { readFileSync, existsSync } from 'node:fs'
import { createInterface } from 'node:readline'
const send = msg => console.log(JSON.stringify(msg))
const forward = localPort => send({event:'agent.forward', localPort, remotePort:Number(process.env.BLOODOS_FORWARD_PORT)})
send({event:'ready', workspace:'/fixture', readOnly:false})
forward(Number(process.env.FIRST))
const timer = setInterval(() => {
    if (!existsSync('event')) return
    const event = readFileSync('event','utf8')
    if (event === 'replace' && !timer.replaced) {
        timer.replaced = true
        forward(Number(process.env.SECOND))
    }
    if (event === 'drop') process.exit()
}, 40)
for await (const line of createInterface({input:process.stdin})) {
    send({...JSON.parse(line), ok:true, chats:[], terminals:[], paths:[]})
}
clearInterval(timer)
"""


class Page(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        color = "#112244" if self.path == "/next" else "#442211"
        self.wfile.write(f"""<title>Import fixture</title><body style="background:{color}">
          <input style="width:200px;height:60px">
          <button style="width:180px;height:50px" onclick="for(let n=1;n<=4;n++)history.pushState(null,'','/phase-'+n)">History</button>
          </body>""".encode())


def wait(label, condition, timeout=9):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(.08)
    raise AssertionError(f"Timed out waiting for {label}")


def x_result(*args):
    return sp.run(["xdotool", *map(str, args)], capture_output=True, text=True, timeout=4)


def x(*args):
    return x_result(*args).stdout.strip()


def desktop_window(app):
    observed = {}

    def mapped():
        if app.poll() is not None:
            raise AssertionError(f"BloodOS exited before mapping with status {app.returncode}")
        # Inspect ownership separately so a missing PID or a different
        # desktop with the same title is distinguishable from no window.
        search = x_result("search", "--onlyvisible", "--name", "^BloodOS$")
        if search.stderr.strip():
            observed["search"] = search.stderr.strip()
        for w in search.stdout.splitlines():
            owner = x_result("getwindowpid", w)
            observed[w] = owner.stdout.strip() or owner.stderr.strip() or "unknown"
            if owner.returncode == 0 and owner.stdout.strip() == str(app.pid):
                return w

    try:
        return wait(f"visible BloodOS window for PID {app.pid}", mapped, timeout=20)
    except AssertionError as error:
        raise AssertionError(f"{error}. Observed windows and owners: {observed}") from error


def key(chord):
    sp.run(["xdotool", "key", "--clearmodifiers", chord], check=True, timeout=4)
    time.sleep(.22)


def type_address(url, *, focus=True):
    if focus:
        key("ctrl+l")
    sp.run(["xdotool", "type", "--clearmodifiers", "--delay", "14", "--", url], check=True, timeout=5)


def open_page(url):
    type_address(url)
    key("Return")


def check_address(url, *, pending=()):
    # A same-document URL update can arrive between selection and copy,
    # clearing the selection. Only retry observation, never the history step.
    deadline = time.monotonic() + 9
    while True:
        sp.run(["xclip", "-selection", "clipboard", "-i"], input=b"sentinel",
               stdout=sp.DEVNULL, stderr=sp.DEVNULL, check=True, timeout=3)
        key("ctrl+l")
        key("ctrl+c")
        text = sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3).decode()
        if text == url:
            return
        if text != "sentinel" and text not in pending:
            raise AssertionError("Copied an unexpected address")
        if not pending or time.monotonic() >= deadline:
            raise AssertionError("Clipboard still holds the sentinel" if text == "sentinel"
                                 else "Address still shows a previous history entry")


def local_lifecycle(folder, app, w, color, server, helper):
    observed = set()

    def owned_helper():
        # Linux lists direct children per thread. Keep the same strict
        # identity checks regardless of which shell thread launched GTK.
        children = set()
        for task in Path(f"/proc/{app.pid}/task").glob("*/children"):
            try:
                children.update(task.read_text().split())
            except (FileNotFoundError, ProcessLookupError):
                continue
        for pid in children:
            proc = Path("/proc") / pid
            try:
                args = (proc / "cmdline").read_bytes().split(b"\0")
                if not (proc / "exe").samefile("/usr/bin/python3"):
                    observed.add("non-Python child")
                elif args[:3] != [b"/usr/bin/python3", b"-I", os.fsencode(helper)]:
                    observed.add("Python child with different arguments")
                elif not (proc / "cwd").samefile(folder):
                    observed.add("helper outside fixture")
                elif (proc / "stat").read_text().rsplit(")", 1)[1].split()[1] != str(app.pid):
                    observed.add("helper with different parent")
                else:
                    return int(pid)
            except (FileNotFoundError, ProcessLookupError):
                continue

    def wait_helper():
        observed.clear()
        try:
            return wait("owned WebKit helper", owned_helper)
        except AssertionError as error:
            details = ", ".join(sorted(observed)) or "no direct children"
            raise AssertionError(f"{error}. Observed {details}. Desktop exit status {app.poll()}") from error

    def detach():
        # Grouped sidebar with one chat and one page.
        x("mousemove", "--window", w, 220, 375, "click", 1)
        time.sleep(.25)
        x("type", "--delay", "14", "--", "move to new window")
        key("Return")
        child = wait("detached browser", lambda: x("search", "--onlyvisible", "--name", "^BloodOS "))
        x("windowactivate", "--sync", child)
        return child

    def retired(child):
        return child not in x("search", "--name", "^BloodOS ").splitlines()

    wait_helper()
    wait("idle after refused open", lambda: not owned_helper())
    child = detach()
    key("alt+F4")
    wait("retirement without a helper", lambda: retired(child))
    x("windowactivate", "--sync", w)

    url = f"http://127.0.0.1:{server.server_port}"
    open_page(url + "/next")
    painted = (17, 34, 68)
    wait("retry in same tab", lambda: color() == painted)
    open_page(BLOCKED)
    check_address(url + "/next")
    key("ctrl+l")
    sp.run(["xclip", "-selection", "clipboard", "-i"], input=(url + "/" + "x" * 65536).encode(),
           stdout=sp.DEVNULL, stderr=sp.DEVNULL, check=True, timeout=3)
    key("ctrl+v")
    key("Return")
    check_address(url + "/next")
    assert color() == painted
    key("ctrl+Tab")
    wait("hide after rejected replacement", lambda: color() != painted)
    key("ctrl+shift+Tab")
    wait("resume after rejected replacement", lambda: color() == painted)

    child = detach()
    pid = wait_helper()
    fd = os.pidfd_open(pid)
    try:
        assert owned_helper() == pid and app.poll() is None
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            key("alt+F4")
            wait("unmapped parent", lambda: not x("search", "--onlyvisible", "--name", "^BloodOS "))
            assert not retired(child), "parent released before park acknowledgement"
        finally:
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            except ProcessLookupError:
                pass
        wait("retirement on helper loss", lambda: retired(child))
    finally:
        os.close(fd)
    x("windowactivate", "--sync", w)
    key("ctrl+r")
    assert not owned_helper() and server.requests == ["/next"]
    open_page(url + "/again")
    wait("restart after crash", lambda: color() == (68, 34, 17))
    assert server.requests == ["/next", "/again"]


def scenario(folder, binary, decoy, first, second, local=False):
    (folder / "relay.mjs").write_text(RELAY)
    state = folder / ("local" if local else "remote")
    env = dict(os.environ, HOME=str(folder), BLOODOS_HOME=str(folder / "state"), BLOODOS_CLIENT=str(folder / "relay.mjs"),
               XDG_STATE_HOME=str(state),
               BLOODOS_WEB_HELPER=str(Path(__file__).with_name("bloodos-web.py").resolve()),
               BLOODOS_SSH="devbox", BLOODOS_FORWARD_PORT=str(decoy.server_port),
               FIRST=str(first.server_port), SECOND=str(second.server_port))
    if local:
        del env["BLOODOS_SSH"], env["BLOODOS_FORWARD_PORT"]
    app = sp.Popen([binary, "--workspace", "/fixture"], cwd=folder, env=env)
    try:
        w = desktop_window(app)

        def connected():
            info = sp.check_output(["xwininfo", "-id", w], text=True, timeout=4)
            if "Map State: IsViewable" not in info:
                return None
            if not re.search(r"Width:\s+1200\b", info) or not re.search(r"Height:\s+780\b", info):
                return None
            left, top = (int(re.search(rf"Absolute upper-left {axis}:\s+(-?\d+)", info)[1]) for axis in "XY")
            r, g, b = ImageGrab.grab(bbox=(left+27, top+756, left+28, top+757)).getpixel((0, 0))
            return (left, top) if g > max(r, b) + 32 else None

        # Openbox can change focus while mapping and positioning the first
        # frame. Settle on the same connected client across two polls before
        # sending Ctrl+N once. Never force focus during the Ctrl+T test.
        previous = None

        def ready():
            nonlocal previous
            assert app.poll() is None, "Desktop exited before startup"
            position = connected()
            if x("getactivewindow") != w:
                x("windowactivate", w)
                position = None
            elif x("getwindowfocus", "-f") != w:
                x("windowfocus", w)
                position = None
            stable = position is not None and position == previous
            previous = position
            return stable

        # Give each scenario an empty private state directory so that its
        # checkpoint proves each shortcut took effect without
        # relying on focus ring pixels at a transient Openbox position.
        def wait_tabs(expected):
            observed = None

            def selected():
                nonlocal observed
                assert app.poll() is None, "Desktop exited during startup"
                for path in (state / "bloodos/device").glob("*.json"):
                    saved = json.loads(path.read_text())
                    tabs = saved["tabs"]
                    observed = [tab["app"] for tab in tabs]
                    return (observed == expected and saved["windows"][0]["active"] == tabs[-1]["id"]
                            and x("getactivewindow") == w and x("getwindowfocus", "-f") == w)

            try:
                wait(f"active {expected[-1]} tab", selected)
            except AssertionError as error:
                raise AssertionError(f"{error}. Tabs: {observed}, foreground: {x('getactivewindow') == w}") from error

        wait("focused connected desktop", ready)
        key("ctrl+n")
        wait_tabs(["chat"])
        key("ctrl+t")
        wait_tabs(["chat", "browser"])
        x0, y0 = wait("connected browser window", connected)

        def color():
            return ImageGrab.grab(bbox=(x0+360, y0+350, x0+361, y0+351)).getpixel((0, 0))

        logical = f"http://localhost:{decoy.server_port}"
        initial = BLOCKED if local else logical + "/"
        # Ctrl+T must give the address field keyboard focus on its own.
        type_address(initial, focus=False)
        check_address(initial)
        key("Return")
        if local:
            return local_lifecycle(folder, app, w, color, first, env["BLOODOS_WEB_HELPER"])

        home, next_page = (68, 34, 17), (17, 34, 68)
        wait("mapped preview", lambda: color() == home)
        # Keep the pointer over the WebView while the URL is selected.
        # With ancestor focus alone X11 can still send typing into the page.
        x("mousemove", "--window", w, 320, 150, "click", 1)
        time.sleep(.3)
        open_page(logical + "/next")
        wait("address edit after child focus", lambda: color() == next_page)
        key("alt+Left")
        wait("native back", lambda: color() == home)
        key("72")  # F6 on Xvfb
        key("alt+Right")
        wait("child forward", lambda: color() == next_page)
        key("ctrl+Tab")
        wait("chat", lambda: color() not in (home, next_page))
        key("ctrl+shift+Tab")
        wait("preserved browser", lambda: color() == next_page)
        # Escape, entering WebKit by keyboard and returning by pointer all
        # abandon an unsubmitted URL. Ctrl+L must select the logical address.
        for chord in ("Escape", "72", "pointer"):
            type_address("https://unused.invalid")
            if chord == "pointer":
                x("mousemove", "--window", w, 320, 150, "click", 1)
                time.sleep(.3)
            else:
                key(chord)
            check_address(logical + "/next")

        # Push four same-document entries, then traverse two interior ones.
        # Both history controls stay enabled, so WebKit need not emit a load.
        x("mousemove", "--window", w, 530, 155, "click", 1)
        history = [logical + "/next"] + [f"{logical}/phase-{n}" for n in range(1, 5)]
        check_address(history[4], pending=history[:4])
        for n in (3, 2):
            key("alt+Left")
            check_address(history[n], pending=[history[n + 1]])
        # A stuck Loading label occupies the trailing edge of the toolbar.
        bar = ImageGrab.grab(bbox=(x0+1120, y0+63, x0+1183, y0+92))
        assert not any(b > r + 35 and b > 180 for r, _, b in bar.getdata()), "stuck Loading"
        (folder / "event").write_text("replace")
        wait("retirement", lambda: color() not in (home, next_page))
        key("alt+Left")
        key("ctrl+r")
        assert second.requests == [] and color() not in (home, next_page)
        open_page(logical + "/again")
        wait("explicit reopen", lambda: color() == home)
        assert second.requests[0] == "/again"
        (folder / "event").write_text("drop")
        wait("relay EOF", lambda: color() not in (home, next_page))
        count = len(second.requests)
        key("alt+Left")
        key("ctrl+r")
        open_page(logical + "/offline")
        time.sleep(.4)
        assert len(second.requests) == count and decoy.requests == []
        assert first.requests[:2] == ["/", "/next"]
    except Exception:
        ImageGrab.grab().save(folder / "failure.png")
        raise
    finally:
        app.terminate()
        app.wait(timeout=5)


def run(binary):
    folder = Path(tempfile.mkdtemp(prefix="bloodos-preview."))
    print(f"Preview test directory {folder}")
    with ExitStack() as stack:
        servers = []
        for _ in range(3):
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Page))
            server.requests = []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
            servers.append(server)
        wm = sp.Popen(["openbox", "--sm-disable"], env=dict(os.environ, HOME=str(folder)))
        try:
            def wm_ready():
                if wm.poll() is not None:
                    raise AssertionError(f"Openbox exited during startup with status {wm.returncode}")
                # get_desktop can print 0 even before a window manager is ready.
                return x_result("get_desktop").returncode == 0

            wait("Openbox desktop", wm_ready)
            scenario(folder, binary, *servers, local=True)
            servers[1].requests.clear()
            scenario(folder, binary, *servers)
        finally:
            wm.terminate()
            wm.wait(timeout=5)
    print("ok: rejected opens, oversized paste, helper loss during parking, restart, remote mapping, child focus, URL drafts, same-document history, tab cycling, forward replacement and relay loss")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--private":
        run(Path(sys.argv[2]))
    else:
        binary = Path(sys.argv[1] if len(sys.argv) > 1 else "out/bloodos").resolve()
        with tempfile.TemporaryDirectory() as runtime:
            sp.run(["xvfb-run", "-a", "-s", "-screen 0 1350x900x24 -nolisten tcp -noreset",
                    "dbus-run-session", "--", sys.executable, "-I", __file__, "--private", binary],
                   env=dict(PATH=os.environ["PATH"], HOME=runtime, XDG_RUNTIME_DIR=runtime, LANG="C.UTF-8",
                            GDK_BACKEND="x11", LIBGL_ALWAYS_SOFTWARE="1"), check=True)

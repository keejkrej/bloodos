"""Integration smoke for scripts/test-desktop. All keyboard input goes to its private X server."""
from contextlib import contextmanager, ExitStack
import ctypes as C
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess as sp
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import NamedTuple

from PIL import Image, ImageGrab


ROOT = Path(__file__).resolve().parents[1]
PROJECT, PROOF = map(Path, sys.argv[1:3])
STATE = Path(os.environ["BLOODOS_HOME"])
SOURCE = PROJECT / "greeting.txt"
MODULE = PROJECT / "preview.mjs"
FIXTURE = Path(__file__).with_name("fixture")
WIDTH, HEIGHT = 1200, 780


def wait(label, condition, timeout=9):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = condition()
        if result:
            return result
        time.sleep(0.10)
    raise AssertionError(f"Timed out waiting for {label}")


def x(*args, search=False):
    p = sp.run(["xdotool", *map(str, args)], capture_output=True, timeout=4)
    if p.returncode and not (search and p.returncode == 1):
        raise AssertionError(f"xdotool {args}: {p.stderr.decode()}")
    return p.stdout.decode().strip()


def key(chord):
    x("key", "--clearmodifiers", chord)


def type_text(text):
    x("type", "--clearmodifiers", "--delay", "18", "--", text)


def clipboard():
    return sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3)


def set_clipboard(data):
    sp.run(["xclip", "-selection", "clipboard", "-i"], input=data, check=True,
           stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3)
    wait("private clipboard owner", lambda: clipboard() == data)


def copy_all():
    key("ctrl+a")
    key("ctrl+c")
    time.sleep(.2)
    return clipboard()


def check_clipboard(expected):
    actual = copy_all()
    if actual != expected:
        first = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                     min(len(actual), len(expected)))
        lf = b"\n"
        raise AssertionError(
            f"Clipboard mismatch at byte index {first}. "
            f"Actual bytes={len(actual)}, newlines={actual.count(lf)}. "
            f"Expected bytes={len(expected)}, newlines={expected.count(lf)}."
        )


@contextmanager
def input_batch(pid, started, w):
    # Deliver pointer and keyboard input in one batch to the verified fixture only.
    proc = Path(f"/proc/{pid}")
    fd = os.pidfd_open(pid)
    try:
        fields = process_fields(pid)
        if (int(fields[1]) != os.getpid() or fields[19] != started
                or not (proc / "exe").samefile(ROOT / "out/bloodos")
                or not (proc / "cwd").samefile(PROJECT)
                or x("getactivewindow") != w or x("getwindowfocus", "-f") != w):
            raise AssertionError("Expected the focused private desktop client")
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            wait("paused desktop", lambda: process_fields(pid)[0] == "T", timeout=3)
            yield
        finally:
            signal.pidfd_send_signal(fd, signal.SIGCONT)
    finally:
        os.close(fd)


def key_batch(pid, started, w, *chords):
    with input_batch(pid, started, w):
        x("key", "--clearmodifiers", *chords)


def pointer_at(w, point, *, held):
    # Openbox can hold a pointer event while X11 dispatches a later key.
    # Check the server's window-relative position and Button1Mask first.
    x11 = C.CDLL("libX11.so.6")
    x11.XOpenDisplay.restype = C.c_void_p
    display = C.c_void_p(x11.XOpenDisplay(None))
    assert display, "Cannot open the private X11 display"
    try:
        root, child, state = C.c_ulong(), C.c_ulong(), C.c_uint()
        rx, ry, px, py = (C.c_int() for _ in range(4))
        ok = x11.XQueryPointer(display, C.c_ulong(int(w)), C.byref(root), C.byref(child),
                               C.byref(rx), C.byref(ry), C.byref(px), C.byref(py), C.byref(state))
        return ok and (px.value, py.value) == point and bool(state.value & 0x100) == held
    finally:
        x11.XCloseDisplay(display)


def saved_tabs():
    store = Path.home() / ".local/state/bloodos/device"
    for path in store.glob("*.json"):
        yield from json.loads(path.read_text())["tabs"]


def draft_newlines(pid, started, w):
    type_text("Inspect the parser")
    key("shift+Return")
    type_text("Check its row limit")
    draft = b"Inspect the parser\nCheck its row limit"
    check_clipboard(draft)

    # Copy left the entire draft selected. Collapse it, then edit the last line.
    key("Right")
    key("shift+Return")
    check_clipboard(draft + b"\n")
    type_text("one")
    key("shift+Return")
    type_text("abc")
    key("Left")
    key("shift+Left")
    key("shift+Return")
    check_clipboard(b"one\na\nc")

    # Calibrate the click with an ordinary insertion instead of assuming glyph widths.
    word = "abcdefghijklmnop"
    point = (430, 292)
    beyond = (600, 292)

    def click_selected():
        type_text(word)
        check_clipboard(word.encode())
        x("mousemove", "--window", w, *point, "click", 1)

    click_selected()
    type_text("X")
    marked = copy_all()
    at = marked.find(b"X")
    assert 0 < at < len(word) and marked.replace(b"X", b"", 1) == word.encode()
    click_selected()
    key("shift+Return")
    check_clipboard(marked.replace(b"X", b"\n"))

    def saved_draft(text, selection=None):
        if selection is None:
            selection = (len(text.encode()),) * 2
        return any(tab["draft"] == text and not tab["started"]
                   and (tab["anchor"], tab["caret"]) == selection
                   for tab in saved_tabs())

    def copy_selection(text, anchor, caret):
        lo, hi = sorted((anchor, caret))
        set_clipboard(b"sentinel")
        key("ctrl+c")
        wait(f"copy bytes {lo} to {hi}", lambda: clipboard() == text.encode()[lo:hi])

    def copy_drag(text, start, destination, anchor, caret):
        wait("draft before drag", lambda: saved_draft(text))
        drag(w, *start, *destination)
        wait(f"drag selection {anchor} to {caret}", lambda: saved_draft(text, (anchor, caret)))
        copy_selection(text, anchor, caret)

    # Drag past the last glyph, then reverse and type before the next frame.
    type_text(word)
    copy_drag(word, point, beyond, at, len(word))
    key("Right")
    wait("collapsed chat selection", lambda: saved_draft(word))
    with input_batch(pid, started, w):
        x("mousemove", "--window", w, *beyond, "mousedown", 1,
          "mousemove", "--window", w, *point, "mouseup", 1)
        wait("mouse release before typing", lambda: pointer_at(w, point, held=False), timeout=3)
        key("x")
    wait("replace backward selection", lambda: saved_draft(word[:at] + "x"))
    check_clipboard((word[:at] + "x").encode())

    # Start on the inactive first row and cross the newline at the same x.
    pair = f"{word}\n{word}"
    set_clipboard(pair.encode())
    key("ctrl+v")
    copy_drag(pair, point, (point[0], point[1] + 21), at, len(word) + 1 + at)
    key("ctrl+a")

    # At 1x the bundled 14 pt Inter draws all four narrow letters before x=390.
    type_text("iiiiWWWW")
    copy_drag("iiiiWWWW", (376, 292), (390, 292), 0, 4)

    # Quick Open owns input even before its first frame. Escape must return
    # the partial selection to the composer without changing the draft.
    with input_batch(pid, started, w):
        key("ctrl+o")
        type_text(SOURCE.name)
    wait("queued Quick Open filename", lambda: copy_all() == SOURCE.name.encode())
    set_clipboard(b"sentinel")
    key_batch(pid, started, w, "Escape", "ctrl+c")
    wait("draft selection after Escape", lambda: clipboard() == b"iiii")
    check_clipboard(b"iiiiWWWW")

    # Eight rows fit. Hold still above the field, then below it over Send.
    rows = "\n".join(f"row {i:02}" for i in range(12))
    set_clipboard(rows.encode())
    key("ctrl+v")
    wait("long draft at end", lambda: saved_draft(rows))
    for start, end, anchor, caret in (
        ((371, 439), (371, 270), rows.index("row 11"), 0),
        ((371, 313), (1056, 480), rows.index("row 01"), len(rows)),
    ):
        try:
            x("mousemove", "--window", w, *start, "mousedown", 1, "mousemove", "--window", w, *end)
            wait(f"scroll selection {anchor} to {caret}",
                 lambda: saved_draft(rows, (anchor, caret)) and pointer_at(w, end, held=True))
        finally:
            x("mouseup", 1)
        wait("release after scrolling", lambda: pointer_at(w, end, held=False), timeout=3)
        copy_selection(rows, anchor, caret)
    key("x")
    wait("replace scrolled selection", lambda: saved_draft("row 00\nx"))
    key("ctrl+a")

    # Up returns to the first row's start. Backspace must spare its first
    # letter even when Right moved the native caret in the same batch.
    set_clipboard(b"abc\ndef")
    key("ctrl+v")
    wait("two-line draft", lambda: saved_draft("abc\ndef"))
    key("Home")
    wait("start of second row", lambda: saved_draft("abc\ndef", (4, 4)))
    key_batch(pid, started, w, "Right", "Up", "BackSpace", "x")
    wait("insertion at draft start", lambda: saved_draft("xabc\ndef", (1, 1)))
    check_clipboard(b"xabc\ndef")

    # Two valid pastes end one UTF-8 byte above the 1 MiB Paste and Undo limit.
    half = 512 * 1024
    large = ""
    for part in ("a" * half, "b" * (half - 1) + "é"):
        set_clipboard(part.encode())
        key("ctrl+v")
        large += part
        wait("large draft paste", lambda: saved_draft(large))
    set_clipboard(b"sentinel")
    key_batch(pid, started, w, "ctrl+a", "ctrl+x")
    wait("oversized Cut kept the selection", lambda: saved_draft(large, (0, len(large.encode()))))
    assert clipboard() == b"sentinel", "Oversized Cut replaced the clipboard"

    # Excluding the last two-byte character brings the selection below the limit.
    prefix = large[:-1].encode()
    key_batch(pid, started, w, "shift+Left", "ctrl+x")
    wait("Cut left only é", lambda: saved_draft("é", (0, 0)))
    wait("Cut copied the exact prefix", lambda: clipboard() == prefix)
    key("ctrl+v")
    wait("Paste restored the draft before é", lambda: saved_draft(large, (len(prefix),) * 2))
    key("ctrl+a")

    # Start with a collapsed caret. Select All and Paste share one frame.
    type_text("replace me")
    wait("unselected draft", lambda: saved_draft("replace me"))
    code = "if ready:\r\n\tprint('雪')\n"
    expected = code.replace("\r\n", "\n")
    set_clipboard(code.encode())
    key_batch(pid, started, w, "ctrl+a", "ctrl+v")
    wait("unsent multiline paste", lambda: saved_draft(expected))
    set_clipboard(b"sentinel")
    check_clipboard(expected.encode())


def paste_and_undo(pid, started, w):
    original = MODULE.read_bytes()
    check_clipboard(original)
    key("Right")  # Collapse the selection at EOF.
    key("Right")
    key("Delete")
    set_clipboard(b"PASTE")

    key_batch(pid, started, w, "ctrl+v", "ctrl+a", "ctrl+c")
    wait("paste before select and copy", lambda: clipboard() == original + b"PASTE")
    key("ctrl+z")
    key("ctrl+Home")
    key("Left")
    key("BackSpace")
    check_clipboard(original)
    assert MODULE.read_bytes() == original


def cut_and_undo(w):
    # Start with a distinct clipboard value and a clean BloodEdit row.
    original = MODULE.read_bytes()
    check_clipboard(original)
    row = (0, 300, 236, 326)
    clean = screen(w).crop(row)
    key("ctrl+Home")
    key("shift+End")
    key("ctrl+x")
    line = original.split(b"\n", 1)[0]
    wait("cut first line", lambda: clipboard() == line)
    check_clipboard(original[len(line):])
    wait("dirty editor after cut", lambda: screen(w).crop(row) != clean)
    key("ctrl+z")
    check_clipboard(original)
    wait("clean editor after undo", lambda: screen(w).crop(row) == clean)


def large_replacement_undo():
    # Together the removed and inserted UTF-8 bytes exceed 1 MiB by one.
    original = MODULE.read_bytes()
    draft = 'rows.push({ item: "Cafe", count: 25, price: 100, source: "A" })\n' * 8192
    replacement = draft.replace("100", "125").replace("Cafe", "Café", 1)
    assert len(draft.encode()) + len(replacement.encode()) == 1024 * 1024 + 1

    def verify(action, text):
        data = text.encode()
        dirty = data != original
        wait(f"{action} large edit checkpoint", lambda: any(
            t["path"] == MODULE.name and t["dirty"] == dirty
            and t["draft"] == (text if dirty else "")
            and t["anchor"] == t["caret"] == len(data) for t in saved_tabs()))
        set_clipboard(b"sentinel")
        key("ctrl+a")
        key("ctrl+c")
        wait(f"{action} large edit copy", lambda: clipboard() == data)
        assert MODULE.read_bytes() == original

    for text in (draft, replacement):
        set_clipboard(text.encode())
        key("ctrl+a")
        key("ctrl+v")
        verify("paste", text)
    for shortcut, text in (("ctrl+z", draft), ("ctrl+shift+z", replacement),
                           ("ctrl+z", draft), ("ctrl+z", original.decode())):
        key(shortcut)
        verify(shortcut, text)


def command(name):
    key("ctrl+shift+p")
    time.sleep(0.16)
    type_text(name)
    key("Return")
    time.sleep(0.25)


def windows():
    # xdotool matches case-insensitively. Exclude the nested bloodos-web.py window.
    return x("search", "--onlyvisible", "--name", "^BloodOS($| )", search=True).splitlines()


def bounds(w):
    info = sp.check_output(["xwininfo", "-id", w], text=True, timeout=3)
    return tuple(int(re.search(k + r":\s+(-?\d+)", info)[1])
                 for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"))


def screen(w):
    left, top, width, height = bounds(w)
    return ImageGrab.grab((left, top, left + width, top + height), xdisplay=os.environ["DISPLAY"])


def evidence(w, name):
    img = screen(w)
    img.save(PROOF / f"{name}.png")
    print("Captured", name)
    return img


def focus(w):
    x("windowactivate", "--sync", w)
    time.sleep(0.12)


def screenshot_on_error():
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(PROOF / "failure.png")


def drag(w, sx, sy, dx, dy):
    # Deliver a real X11 pointer grab, including motion across frames.
    x("mousemove", "--window", w, sx, sy, "mousedown", "1")
    for step in range(1, 13):
        x("mousemove", "--window", w, sx + (dx - sx) * step // 12, sy + (dy - sy) * step // 12)
        time.sleep(0.03)
    x("mouseup", "1")
    time.sleep(0.3)


def children(pid):
    for proc in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            yield from map(int, proc.read_text().split())
        except FileNotFoundError:
            pass


def family(pid):
    yield pid
    for child in children(pid):
        yield from family(child)


class ProcessUsage(NamedTuple):
    ticks: int
    pss_kib: int
    start_ticks: int


def process_fields(pid):
    # The comm field may contain spaces and parentheses. The remaining
    # fields start at 3. Start time (field 22) detects PID reuse.
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()


def usage(pid, *, stable_host=None, expect_web=False):
    groups = {"desktop": [pid], "host": [], "web": []}
    for child in children(pid):
        try:
            cmd = Path(f"/proc/{child}/cmdline").read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            if stable_host is not None:
                raise AssertionError("Desktop child exited during sampling. Rerun on an idle host.")
            continue
        name = "host" if b"host/client.mjs" in cmd else "web"
        if name == "web" and stable_host is not None:
            assert expect_web and not groups["web"], "Unexpected desktop child"
            assert bytes(ROOT / "out/bloodos-web.py") in cmd.split(b"\0"), "Unrecognized WebView helper"
        groups[name].extend(family(child))
    table = {}
    for group, pids in groups.items():
        stats = {}
        for p in pids:
            try:
                f = process_fields(p)
                pss = re.search(r"^Pss:\s+(\d+)", Path(f"/proc/{p}/smaps_rollup").read_text(), re.M)
                if not pss:
                    raise ProcessLookupError("No PSS reading")
                stats[p] = ProcessUsage(int(f[11]) + int(f[12]), int(pss[1]), int(f[19]))
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                if stable_host is not None:
                    raise AssertionError("Incomplete process sample. Check /proc access and rerun.")
                print("Excluded unavailable PID", p)
        if stats:
            table[group] = stats
    if stable_host is not None:
        assert stable_host in table.get("host", {}), "Measurement excludes the original local service"
        assert ("web" in table) == expect_web, f"Unexpected WebView process tree: {table.get('web')}"
    return table


def sample(pid, label, seconds=2, *, stable_host=None, expect_web=False):
    baseline = usage(pid, stable_host=stable_host, expect_web=expect_web)
    start = time.monotonic()
    time.sleep(seconds)
    data = usage(pid, stable_host=stable_host, expect_web=expect_web)
    elapsed = time.monotonic() - start
    if stable_host is not None:
        def members(groups):
            return {(group, p, row.start_ticks) for group, rows in groups.items() for p, row in rows.items()}
        if members(data) != members(baseline):
            raise AssertionError("Processes changed during idle CPU sampling. Let the host settle and rerun.")
    print(f"{label} after {elapsed:.1f} s")
    for group, rows in data.items():
        original = baseline.get(group, {})
        ticks = sum(row.ticks - original[p].ticks for p, row in rows.items()
                    if p in original and original[p].start_ticks == row.start_ticks)
        cpu = ticks * 100 / os.sysconf('SC_CLK_TCK') / elapsed
        memory = sum(row.pss_kib for row in rows.values()) / 1024
        print(f"  {group} ({len(rows)} PIDs): {memory:.1f} MiB PSS, {cpu:.2f}% of one core")
    return baseline, data


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((FIXTURE / "preview.html").read_bytes())


def scenario(pid, start, port):
    started = process_fields(pid)[19]
    first = wait("BloodOS window", lambda: next(iter(windows()), None))
    focus(first)
    wait("first rendered frame", lambda: screen(first).getextrema()[0][1] > 170)
    print(f"Fresh launch to first displayed frame (single run): {time.monotonic() - start:.3f}s")
    wait("connected local host", lambda: any(STATE.glob("workspaces/*/userdata/secrets/bloodos-operator.json")))
    time.sleep(.5)
    evidence(first, "01-home")
    sample(pid, "Main screen")
    key("ctrl+n")
    time.sleep(0.2)
    draft_newlines(pid, started, first)
    fixture = Path.home() / "stand-in.log"
    assert not fixture.exists() or '"turn/started"' not in fixture.read_text(), "Draft edits sent a prompt"
    type_text("Check the CSV import")
    key("Return")
    wait("offline stand-in response", lambda: fixture.exists() and
         "The stand-in ran its command (one two)." in fixture.read_text(), timeout=20)
    time.sleep(0.5)
    evidence(first, "02-chat")
    # On Xvfb, xdotool resolves the symbol F11 as Alt+F11. Use its X keycode.
    key(95)
    wait("full screen", lambda: bounds(first)[2:] == (1700, 1060))
    evidence(first, "02-chat-fullscreen")
    key(95)
    wait("restored size", lambda: bounds(first)[2:] == (WIDTH, HEIGHT))
    key("ctrl+shift+t")
    time.sleep(0.9)
    type_text("node check.mjs && touch verified")
    key("Return")
    wait("PTY command in the selected checkout", (PROJECT / "verified").exists)
    time.sleep(.25)
    evidence(first, "03-pty")
    command("open file")
    time.sleep(0.2)
    type_text(MODULE.name)
    time.sleep(0.4)
    key("Return")
    time.sleep(0.5)
    paste_and_undo(pid, started, first)
    cut_and_undo(first)
    large_replacement_undo()
    key("ctrl+Home")
    key("shift+End")
    type_text("const PREVIEW_LIMIT = 50")
    time.sleep(0.25)
    sidebar = (0, 150, 236, 560)
    before = evidence(first, "04-editor").crop(sidebar)
    command("ungroup")
    assert evidence(first, "05-ungrouped").crop(sidebar) != before, "Sidebar did not ungroup"
    command("group by app")
    grouped = evidence(first, "06-grouped")
    assert grouped.crop(sidebar) == before, "Grouping did not restore the rows"
    command("tile right")
    split = evidence(first, "06-split")
    seam = (720, 500)
    assert grouped.getpixel(seam) != split.getpixel(seam), "Missing split divider"
    command("remove split")
    original = (FIXTURE / MODULE.name).read_text()
    assert MODULE.read_text() == original, "Dirty draft leaked to disk"
    sample(pid, "Before browser")
    # Tear-off a session, switch workspace, then save that same draft.
    drag(first, 80, 313, WIDTH + 85, 270)
    second = wait("second native window", lambda: next((w for w in windows() if w != first), None))
    focus(second)
    assert set(windows()) == {first, second}
    evidence(second, "07-torn")
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(PROOF / "07-windows.png")
    # The command and its submission can arrive with the opening shortcut.
    with input_batch(pid, started, second):
        key("ctrl+shift+p")
        type_text("new workspace")
        key("Return")
    other = wait("a second workspace", lambda: next((w for w in windows() if w not in [first, second]), None))
    focus(other)
    wait("inactive workspace hidden", lambda: windows() == [other])
    evidence(other, "08-workspace")
    command("switch to workspace 1")
    wait("original pair of windows", lambda: set(windows()) == {first, second})
    focus(second)
    evidence(second, "09-restored")
    key("ctrl+s")
    wait("saved draft after tear-off", lambda: MODULE.read_text() == original.replace("25", "50"))
    x("mousemove", "--window", second, 405, 151, "click", 1)
    check_clipboard(MODULE.read_bytes())
    # The address must reach the new tab even with all editor text selected.
    url = f"http://127.0.0.1:{port}/"
    with input_batch(pid, started, second):
        key("ctrl+t")
        type_text(url)
    wait("new browser tab", lambda: any(t["app"] == "browser" for t in saved_tabs()))
    assert any(t["path"] == MODULE.name and not t["dirty"] for t in saved_tabs()), "Address edited the file"
    key("ctrl+a")
    key("ctrl+c")
    wait("queued browser address", lambda: clipboard() == url.encode())
    start = time.monotonic()
    key("Return")
    wait("local WebView", lambda: screen(second).getpixel((850, 600)) == (237, 242, 247))
    print(f"Preview enter-to-paint: {time.monotonic() - start:.3f}s")
    evidence(second, "10-browser")
    sample(pid, "With browser")
    command("save screenshot")
    key("ctrl+a")
    capture = PROJECT / "capture.png"
    type_text(str(capture))
    key("Return")
    wait("window capture", lambda: capture.exists() and capture.stat().st_size > 100)
    time.sleep(0.2)
    with Image.open(capture) as png:
        assert png.size == (WIDTH, HEIGHT) and png.getpixel((850, 600))[:3] == (237, 242, 247)
    shutil.copyfile(capture, PROOF / "11-window-capture.png")
    # This click changes DOM state. A reload during transfer would lose it.
    x("mousemove", "--window", second, 446, 553, "click", 1)
    imported = (221, 238, 230)
    wait("preview button", lambda: screen(second).getpixel((850, 600)) == imported)
    drag(second, 80, 375, WIDTH + 85, 270)
    third = wait("detached WebView", lambda: next((w for w in windows() if w not in [first, second]), None))
    focus(third)
    wait("preserved browser state", lambda: screen(third).getpixel((850, 600)) == imported)
    evidence(third, "12-browser-detached")
    # Keep one strip of the browser visible while focusing the other window.
    x("windowmove", third, 0, 0)
    x("windowmove", first, 495, 0)
    focus(first)
    assert screen(third).getpixel((340, 620)) == imported
    key("ctrl+shift+p")
    time.sleep(.4)
    assert screen(third).getpixel((340, 620)) == imported, "Another window's palette hid the browser"
    key("Escape")
    focus(third)
    x("key", "alt+F4")
    wait("browser window closed", lambda: set(windows()) == {first, second})
    focus(first)
    wait("rejoined browser state", lambda: screen(first).getpixel((850, 600)) == imported)
    evidence(first, "13-browser-returned")
    key("ctrl+w")
    wait("closed browser tab", lambda: screen(first).getpixel((850, 600)) != imported)
    time.sleep(.5)
    sample(pid, "Closed browser")


def stop_service():
    # The host outlives the client. Pin process identities before signalling
    # the verified server, then let its PTYs and providers finish exiting.
    for path in STATE.glob("workspaces/*/userdata/server-runtime.json"):
        with ExitStack() as handles:
            def track(pid):
                fd = os.pidfd_open(pid)
                handles.callback(os.close, fd)
                return fd

            try:
                pid = json.loads(path.read_text())["pid"]
                server = track(pid)
                binary = os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
                args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except (ProcessLookupError, FileNotFoundError):
                continue
            if binary != str((ROOT / "out/bloodcode").resolve()) or args[1:2] != [b"serve"]:
                continue
            if (b"--base-dir", os.fsencode(path.parent.parent)) not in zip(args, args[1:]):
                continue
            pending = {server}
            for child in family(pid):
                if child == pid:
                    continue
                try:
                    pending.add(track(child))
                except ProcessLookupError:
                    pass
            try:
                signal.pidfd_send_signal(server, signal.SIGTERM)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + 8
            while pending:
                exited, _, _ = select.select(pending, [], [], max(0, deadline - time.monotonic()))
                if not exited:
                    raise AssertionError(f"{len(pending)} private host processes failed to exit")
                pending.difference_update(exited)


@contextmanager
def workspace(preview=Preview):
    if PROJECT.parent != Path.home().parent or not PROJECT.parent.name.startswith("bloodos-test."):
        raise SystemExit("Run scripts/test-desktop in an isolated desktop.")
    SOURCE.write_text("Hello\n")
    for module in FIXTURE.glob("*.mjs"):
        shutil.copyfile(module, PROJECT / module.name)
    commit = ["-c", "user.name=Smoke", "-c", "user.email=smoke@example.invalid", "commit", "-qm", "Fixture"]
    for args in (["init", "-q"], ["add", "."], commit):
        sp.run(["git", *args], cwd=PROJECT, check=True)
    with HTTPServer(("127.0.0.1", 0), preview) as web, (PROOF / "log").open("w") as log:
        Thread(target=web.serve_forever, daemon=True).start()
        wm = sp.Popen(["openbox", "--sm-disable"], stdout=log, stderr=log)
        try:
            time.sleep(0.4)
            yield log, web.server_port
        finally:
            try:
                stop_service()
            finally:
                wm.terminate()
                wm.wait(timeout=5)


@contextmanager
def client(log, project=PROJECT, *args, read_only=False, trim_fd=None):
    env = dict(os.environ)
    if read_only:
        env["BLOODOS_READ_ONLY"] = "1"
    launcher = ROOT / "scripts/run"
    if trim_fd is not None:
        # On private X11 launch the desktop directly so no shell loads the observer.
        launcher = ROOT / "out/bloodos"
        env.update(LD_PRELOAD=str(PROJECT.parent / "trim_observer.so"), BLOODOS_TEST_TRIM_FD=str(trim_fd))
    app = sp.Popen([launcher, "--workspace", project, *args],
                   cwd=project, stdout=log, stderr=log, env=env,
                   pass_fds=() if trim_fd is None else (trim_fd,))
    try:
        yield app
    except Exception:
        screenshot_on_error()
        raise
    finally:
        if app.poll() is None:
            app.terminate()
            try:
                app.wait(timeout=5)
            except sp.TimeoutExpired:
                app.kill()
                app.wait()


def main(scenario=scenario, preview=Preview):
    with workspace(preview) as (log, port):
        start = time.monotonic()
        with client(log) as app:
            scenario(app.pid, start, port)
    print("PASS desktop smoke")


if __name__ == "__main__":
    main()

"""Optional synthetic 3 vs. 63 session sample on the private X11 desktop.

Each set has one settled 100-message offline chat, a draft, a 100 KiB file
and a live shell with 1,000 lines of scrollback. Report the actual delivered
history size. Time visible glyph changes independently of full-screen grabs.
"""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time

from PIL import ImageChops, ImageGrab


sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import organization
import stress_history
import thread_usage
import x11_echo


def session(sets, panel, mode):
    # Check persisted state outside the timer. A missed shortcut, scrolled
    # header or dropped tab would otherwise silently change the workload.
    def ready():
        state = organization.state()
        tabs = [t for t in state["tabs"] if t["open"]]
        if [t["app"] for t in tabs] != ["chat", "terminal", "editor"] * sets:
            return
        window, = state["windows"]
        active = next(t for t in reversed(tabs) if t["app"] == panel.lower())
        groups = set() if mode == "expanded" else {"chat", "editor", "terminal", "browser"}
        if (state["grouped"] and set(state["collapsed"]) == groups
                and window["sidebar"] == (mode != "hidden") and window["active"] == active["id"]):
            return active["id"], active["caret"], active["anchor"]

    return ui.wait(f"{sets*3} sessions, {mode}, {panel}", ready)


def latency(w, sets, panel, mode):
    label = f"{sets*3} sessions {mode} {panel}"
    content_left = 0 if mode == "hidden" else 260
    ui.evidence(w, label)
    x11_echo.measure(w, ui.screen, panel, label, content_left)
    # Preserve the original benchmark as an upper bound including xdotool,
    # full Xvfb screen readback and pixel comparison in the test driver.
    left, top, width, height = ui.bounds(w)
    area = (left + content_left, top + 60, left + width - 18, top + height - 15)

    def pixels():
        return ImageGrab.grab(area, xdisplay=os.environ["DISPLAY"]).convert("L")

    samples = []
    time.sleep(.25)
    for char in ["x", "BackSpace"] * 50:
        before = pixels()
        start = time.monotonic()
        ui.x("key", "--delay", "1", char)
        while True:
            changed = ImageChops.difference(before, pixels())
            elapsed = time.monotonic() - start
            if sum(changed.histogram()[60:]) > 25:
                samples.append(elapsed * 1000)
                break
            if elapsed > 1:
                raise AssertionError(f"No visible {label} echo for {char}")
        time.sleep(.015)
    print(f"{label} full-screen comparison, 100 keys, p95 {sorted(samples)[94]:.1f} ms")


def compare(w, sets, panel):
    active = session(sets, panel, "expanded")
    latency(w, sets, panel, "expanded")
    # Visiting a session expands its group and can scroll the list.
    # Collapse top down, then toggle the sidebar to return input focus.
    headers = (205, 236, 267, 298)
    if sets > 1:
        ui.x("mousemove", "--window", w, 80, 400, "click", "--repeat", 65, "--delay", 15, 4)
        time.sleep(.25)
    for y in headers:
        ui.x("mousemove", "--window", w, 80, y, "click", 1)
    for mode in ("hidden", "collapsed"):
        ui.key("ctrl+shift+b")
        assert session(sets, panel, mode) == active
        latency(w, sets, panel, mode)
    for y in reversed(headers):
        ui.x("mousemove", "--window", w, 80, y, "click", 1)
    assert session(sets, panel, "expanded") == active


def scenario(pid, start, port):
    w = ui.wait("BloodOS window", lambda: next(iter(ui.windows()), None))
    stress_history.install()
    ui.focus(w)
    for n in range(21):
        # 80 columns including the newline.
        (ui.PROJECT / f"rows{n:02}.txt").write_text(("x" * 79 + "\n") * 1280)
    sp.run(["git", "add", "."], cwd=ui.PROJECT, check=True)
    ui.wait("isolated server", lambda: any(ui.STATE.glob("workspaces/*/userdata/server-runtime.json")))
    time.sleep(.75)
    runtime, = ui.STATE.glob("workspaces/*/userdata/server-runtime.json")
    server = json.loads(runtime.read_text())["pid"]
    initial = None
    for n in range(21):
        ui.key("ctrl+n")
        time.sleep(.22)
        stress_history.submit(n)
        ui.type_text(f"Draft {n} ")

        ui.key("ctrl+shift+t")
        time.sleep(.6)
        marker = ui.PROJECT / f"ready{n}"
        ui.type_text(f"seq 1 1000 && touch {marker.name}")
        ui.key("Return")
        ui.wait("shell scrollback", marker.exists)

        ui.command("open file")
        ui.type_text(f"rows{n:02}.txt")
        time.sleep(.35)
        ui.key("Return")
        time.sleep(.4)
        print(f"Opened set {n+1}")
        if n in [0, 20]:
            label = f"{3*(n+1)} sessions"
            stress_history.inspect(n + 1)
            # Finish opening every tab before timing any of the three. Walk
            # backwards through this set, then return to the editor for idle.
            compare(w, n + 1, "Editor")
            ui.key("ctrl+shift+Tab")
            time.sleep(.25)
            compare(w, n + 1, "Terminal")
            ui.key("ctrl+shift+Tab")
            time.sleep(.25)
            compare(w, n + 1, "Chat")
            ui.key("ctrl+Tab")
            time.sleep(.25)
            ui.key("ctrl+Tab")
            session(n + 1, "Editor", "expanded")
            ui.evidence(w, label)
            print("Settling for 60s")
            time.sleep(60)
            # The budget compares PSS at the start of the idle CPU interval.
            with thread_usage.profile(pid):
                groups, _ = ui.sample(pid, label, 60, stable_host=server)
            memory = groups["desktop"][pid].pss_kib / 1024
            print(f"{label} after 60s idle, desktop {memory:.1f} MiB PSS")
            if initial is None:
                initial = memory
            else:
                print(f"Desktop growth from 3 to 63 sessions {memory - initial:+.1f} MiB PSS")
            # Confirm the host still serves the settled history after provider
            # retirement. Keep the extra read-only connection outside the timer.
            stress_history.inspect(n + 1)
            assert json.loads(runtime.read_text())["pid"] == server, "Local service restarted"


if __name__ == "__main__":
    ui.main(scenario)

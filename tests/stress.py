"""Optional synthetic 3 vs. 63 session sample on the private X11 desktop.

Each set has one draft, a 100 KiB file and a live shell with 1,000 lines of
scrollback. The draft stays unsent, so these numbers exclude chat history.
"""
import os
from pathlib import Path
import subprocess as sp
import sys
import time

from PIL import ImageChops, ImageGrab


sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui


def latency(w, label):
    # Upper bound, including xdotool, Xvfb screen readback and pixel comparison.
    left, top, width, height = ui.bounds(w)
    area = (left + 260, top + 60, left + width - 18, top + height - 15)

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
    print(f"{label} visible change, 100 keys, p95 {sorted(samples)[94]:.1f} ms")


def scenario(pid, start, port):
    w = ui.wait("BloodOS window", lambda: next(iter(ui.windows()), None))
    ui.focus(w)
    for n in range(21):
        # 80 columns including the newline.
        (ui.PROJECT / f"rows{n:02}.txt").write_text(("x" * 79 + "\n") * 1280)
    sp.run(["git", "add", "."], cwd=ui.PROJECT, check=True)
    ui.wait("isolated server", lambda: any(ui.STATE.glob("workspaces/*/userdata/server-runtime.json")))
    time.sleep(.75)
    for n in range(21):
        ui.key("ctrl+n")
        time.sleep(.22)
        ui.type_text(f"Draft {n} ")
        if n in [0, 20]:
            latency(w, "Chat")
        ui.key("ctrl+shift+t")
        time.sleep(.6)
        marker = ui.PROJECT / f"ready{n}"
        ui.type_text(f"seq 1 1000 && touch {marker.name}")
        ui.key("Return")
        ui.wait("shell scrollback", marker.exists)
        if n in [0, 20]:
            latency(w, "Terminal")
        ui.command("open file")
        ui.type_text(f"rows{n:02}.txt")
        time.sleep(.35)
        ui.key("Return")
        time.sleep(.4)
        print(f"Opened set {n+1}")
        if n in [0, 20]:
            label = f"{3*(n+1)} sessions"
            latency(w, "Editor")
            ui.evidence(w, label)
            print("Settling for 60s")
            time.sleep(60)
            ui.sample(pid, label, 60)


if __name__ == "__main__":
    ui.main(scenario)

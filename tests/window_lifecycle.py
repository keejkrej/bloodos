"""Measure the desktop as one unsaved BloodEdit tab moves between native windows."""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import recovery


DRAFT = "Keep this edit"
IDLE = 1.5


def detach(first):
    ui.drag(first, 77, 267, ui.WIDTH + 85, 270)
    child = ui.wait("detached editor", lambda: next((w for w in ui.windows() if w != first), None))
    ui.focus(child)
    recovery.copy_all(DRAFT)
    return child


def close_detached(first):
    ui.key("alt+F4")
    # A hidden window would also disappear from the visible list.
    ui.wait("retired window", lambda: ui.x("search", "--name", "^BloodOS($| )", search=True) == first)
    ui.focus(first)
    recovery.copy_all(DRAFT)


def sample(pid, server, label):
    ui.usage(pid, stable_host=server, expect_web=False)
    proc = Path(f"/proc/{pid}")
    fds = len(list((proc / "fd").iterdir()))
    threads = len(list((proc / "task").iterdir()))
    stats = (proc / "smaps_rollup").read_text().splitlines()
    memory = {line.split(":")[0]: int(line.split()[1]) / 1024
              for line in stats if line.startswith(("Pss:", "Pss_Anon:"))}
    # The named heap excludes anonymous mappings used by other arenas.
    heap = 0
    with (proc / "smaps").open() as maps:
        for line in maps:
            if line.endswith("[heap]\n"):
                heap += next(int(row.split()[1]) for row in maps if row.startswith("Pss:"))
    print(f"{label}: desktop PSS {memory['Pss']:.1f} MiB, anonymous PSS {memory['Pss_Anon']:.1f} MiB, "
          f"heap PSS {heap / 1024:.1f} MiB, {threads} threads, {fds} FDs")
    return fds


def exercise(pid, first, cycles, settle):
    runtime, = ui.STATE.glob("workspaces/*/userdata/server-runtime.json")
    server = json.loads(runtime.read_text())["pid"]
    original = ui.SOURCE.read_bytes()
    recovery.edit(ui.SOURCE.name, DRAFT)
    path = recovery.checkpoint("dirty editor", lambda tabs: recovery.draft(tabs, DRAFT))
    editor, = recovery.snapshot(path)
    ui.evidence(first, "01-editor")
    time.sleep(IDLE)
    baseline = sample(pid, server, "Before first move")

    for i in range(1, cycles + 1):
        start = time.monotonic()
        child = detach(first)
        if i == 1:
            ui.evidence(child, "02-detached")
            sample(pid, server, "Two windows")
        close_detached(first)
        # Allow idle cleanup after the last input, not just X11 retirement.
        time.sleep(IDLE)
        assert ui.SOURCE.read_bytes() == original, "Moving the editor saved the draft"
        returned, = recovery.snapshot(path)
        assert returned["id"] == editor["id"] and returned["window"] == 1
        assert returned["dirty"] and returned["draft"] == DRAFT
        elapsed = time.monotonic() - start
        fds = sample(pid, server, f"Closed {i}/{cycles} ({elapsed:.2f} s including {IDLE} s idle)")
        assert fds <= baseline, f"Desktop FDs grew from {baseline} to {fds}"

    time.sleep(settle)
    assert sample(pid, server, f"After {settle} s idle") <= baseline
    assert ui.SOURCE.read_bytes() == original
    ui.evidence(first, "03-returned")
    ui.key("ctrl+s")
    ui.wait("save returned draft", lambda: ui.SOURCE.read_text() == DRAFT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycles", type=int, nargs="?", default=20)
    parser.add_argument("settle_seconds", type=int, nargs="?", default=10)
    args = parser.parse_args(sys.argv[3:])
    if not (2 <= args.cycles <= 240 and 1 <= args.settle_seconds <= 600):
        parser.error("Use 2–240 cycles and 1–600 seconds to settle")
    with ui.workspace() as (log, _), recovery.launch(log) as (app, window):
        exercise(app.pid, window, args.cycles, args.settle_seconds)
        recovery.close(app)
    print("PASS editor draft, window retirement and desktop descriptors")

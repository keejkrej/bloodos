"""Measure real Browser tabs in one idle desktop on the private X11 display."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sys
import time

import gi
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import recovery


READY = (237, 242, 247)
IMPORTED = (221, 238, 230)


def alive(identity):
    pid, start = identity
    try:
        # Keep counting zombies and descendants reparented outside the helper.
        return int(ui.process_fields(pid)[19]) == start
    except (FileNotFoundError, ProcessLookupError):
        return False


def retired(identities):
    deadline = time.monotonic() + 12
    while pending := [identity for identity in identities if alive(identity)]:
        if time.monotonic() > deadline:
            raise AssertionError(f"WebView processes left behind (PID, start ticks): {pending}")
        time.sleep(.1)


def identities(groups):
    return {(p, row.start_ticks) for p, row in groups["web"].items()}


def report(groups):
    client_kib = 0
    descriptors = {}
    for name in ("desktop", "web"):
        rows = groups.get(name, {})
        client_kib += sum(row.pss_kib for row in rows.values())
        if rows:
            fds = sum(len(os.listdir(f"/proc/{p}/fd")) for p in rows)
            descriptors[name] = fds
            ids = " ".join(f"{p}/{row.start_ticks}" for p, row in rows.items())
            print(f"  {name}: {fds} FDs, PID/start ticks {ids}")
    return client_kib / 1024, descriptors["desktop"]


def open_page(w, color, port, *, cold):
    label = "Cold" if cold else "Warm"
    # Open exactly once. Wait for the new tab before typing and require a
    # fresh copy of the complete address before timing a single submission.
    expected = ["browser"] * (1 if cold else 2)
    ui.key("ctrl+t")
    recovery.checkpoint("new Browser tab", lambda tabs: [tab["app"] for tab in tabs] == expected)
    url = f"http://127.0.0.1:{port}/private"
    ui.type_text(url)
    recovery.copy_all(url)
    assert color() != READY, "Already looking at a fresh page"
    start = time.monotonic()
    ui.x("key", "--delay", "1", "Return")
    while color() != READY:
        if time.monotonic() - start > 12:
            raise AssertionError(f"{label} fixture did not paint")
        time.sleep(.005)
    print(f"{label} Enter to paint: {time.monotonic() - start:.3f} s")
    # Prove the fixture accepts input, not just that its background appeared.
    if cold:
        ui.x("mousemove", "--window", w, 446, 553, "click", 1)
        ui.wait("Import button response", lambda: color() == IMPORTED)
        print(f"  Enter to visible Import response: {time.monotonic() - start:.3f} s")


@contextmanager
def paused_helper(pid, both):
    # Pin and recheck this private desktop's sampled Python child before
    # delaying GTK. WebKit's workers and the desktop continue to run.
    helper, = {p for p, _ in both}.intersection(ui.children(pid))
    proc = Path(f"/proc/{helper}")
    fd = os.pidfd_open(helper)
    try:
        fields = ui.process_fields(helper)
        assert int(fields[1]) == pid and (helper, int(fields[19])) in both
        assert (proc / "cwd").samefile(ui.PROJECT)
        assert (proc / "exe").samefile("/usr/bin/python3")
        assert (proc / "cmdline").read_bytes().split(b"\0")[:3] == [
            b"/usr/bin/python3", b"-I", bytes(ui.ROOT / "out/bloodos-web.py")]
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            ui.wait("paused WebView helper", lambda: ui.process_fields(helper)[0] == "T")
            yield
        finally:
            signal.pidfd_send_signal(fd, signal.SIGCONT)
    finally:
        os.close(fd)


def round_trip(pid, w, both):
    path = recovery.checkpoint("Browser pair", lambda tabs: len(tabs) == 2)
    original, peer = (t["id"] for t in recovery.snapshot(path))
    ui.drag(w, 80, 329, ui.WIDTH + 85, 270)
    child = ui.wait("detached Browser", lambda: next((win for win in ui.windows() if win != w), None))
    ui.focus(child)
    ui.wait("detached import", lambda: ui.screen(child).getpixel((850, 600)) == IMPORTED)
    ui.wait("detached ownership", lambda: any(t["id"] == original and t["window"] != 1
                                              for t in recovery.snapshot(path)))

    def retired_window():
        return child not in ui.x("search", "--name", "^BloodOS ", search=True).splitlines()

    # Move the session first. Closing an occupied window would instead
    # transfer and close together, missing the pending reparent race.
    with paused_helper(pid, both):
        # Opening the menu can park a visible page, so delay that too.
        ui.x("mousemove", "--window", child, 220, 329, "click", 1)
        time.sleep(.25)
        ui.type_text("move to bloodos")
        ui.key("Return")
        ui.wait("both tabs returned", lambda: {t["id"]: t["window"] for t in recovery.snapshot(path)}
                == {original: 1, peer: 1})
        ui.focus(child)
        ui.key("alt+F4")
        ui.wait("empty window hidden", lambda: ui.windows() == [w])
        assert not retired_window(), "Old parent destroyed before WebView reparent"
    ui.wait("old parent released", retired_window)
    ui.focus(w)
    ui.wait("returned import", lambda: ui.screen(w).getpixel((850, 600)) == IMPORTED)


def exercise(pid, w, port, cycles, idle):
    root = Gdk.get_default_root_window()
    left, top, _, _ = ui.bounds(w)

    def color():
        # One pixel in the fixture's background, on a persistent connection.
        return tuple(Gdk.pixbuf_get_from_window(root, left + 850, top + 600, 1, 1).get_pixels()[:3])

    def backgrounds():
        # Sample both pane backgrounds in the same frame below the form.
        shot = ui.screen(w)
        return shot.getpixel((450, 695)), shot.getpixel((880, 695))

    runtime, = ui.STATE.glob("workspaces/*/userdata/server-runtime.json")
    server = json.loads(runtime.read_text())["pid"]

    def sample(label, *, web=False):
        _, end = ui.sample(pid, label, idle, stable_host=server, expect_web=web)
        return end

    initial, baseline_fds = report(sample("Before first open"))
    for cycle in range(1, cycles + 1):
        print(f"Cycle {cycle}/{cycles}")
        open_page(w, color, port, cold=True)
        time.sleep(.75)
        single = sample("One page", web=True)
        memory, _ = report(single)
        print(f"  Client PSS vs before first open: {memory - initial:+.1f} MiB")
        open_page(w, color, port, cold=False)
        time.sleep(.5)
        pair = sample("Two pages", web=True)
        pair_memory, _ = report(pair)
        print(f"  Client PSS vs before first open: {pair_memory - initial:+.1f} MiB")
        print(f"  Client PSS vs one page: {pair_memory - memory:+.1f} MiB")
        first, both = identities(single), identities(pair)
        assert first < both, "The new tab did not preserve the first page and add its own processes"
        assert color() == READY, "Second page changed while idle"
        ui.command("tile right")
        ui.wait("both tiled pages", lambda: backgrounds() == (READY, IMPORTED))
        tiled = sample("Two tiled pages", web=True)
        tiled_memory, _ = report(tiled)
        print(f"  Client PSS vs before first open: {tiled_memory - initial:+.1f} MiB")
        print(f"  Client PSS vs two tabs: {tiled_memory - pair_memory:+.1f} MiB")
        assert identities(tiled) == both, "Tiling changed WebView processes"
        assert backgrounds() == (READY, IMPORTED), "Tiled pages lost their state"
        if cycle == 1:
            ui.evidence(w, "00-tiled")
        ui.command("remove split")
        ui.wait("original page restored", lambda: backgrounds() == (IMPORTED, IMPORTED))
        round_trip(pid, w, both)
        ui.key("ctrl+Tab")
        ui.wait("unchanged second page", lambda: backgrounds() == (READY, READY))
        switched = ui.usage(pid, stable_host=server, expect_web=True)
        assert identities(switched) == both, "Moving or switching tabs changed WebView processes"
        assert recovery.Preview.visits == 2 * cycle, "Browser navigation was replayed"
        print("  Live tab returned, old parent retired, both pages preserved without reload")
        ui.key("ctrl+w")
        ui.wait("preserved import after closing peer", lambda: color() == IMPORTED)
        retired(both - first)
        remaining = sample("Original page", web=True)
        report(remaining)
        assert identities(remaining) == first, "Surviving page changed processes"
        assert color() == IMPORTED, "Surviving page lost its state"
        if cycle == 1:
            ui.evidence(w, "01-preserved")
        start = time.monotonic()
        ui.key("ctrl+w")
        ui.wait("last page hidden", lambda: color() != IMPORTED)
        retired(both)
        print(f"Last close to exit of observed WebView processes: {time.monotonic() - start:.3f} s")
        recovery.checkpoint("all tabs closed", lambda tabs: not tabs)
        closed, fds = report(sample("After retirement"))
        assert fds <= baseline_fds, f"Desktop FDs grew from {baseline_fds} to {fds} after close"
        print(f"  Client PSS vs before first open: {closed - initial:+.1f} MiB")
    ui.evidence(w, "02-retired")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycles", type=int, nargs="?", default=2)
    parser.add_argument("idle_seconds", type=int, nargs="?", default=1)
    args = parser.parse_args(sys.argv[3:])
    if not (2 <= args.cycles <= 240 and 1 <= args.idle_seconds <= 60):
        parser.error("Use 2–240 cycles and 1–60 idle seconds")
    with ui.workspace(recovery.Preview) as (log, port), recovery.launch(log) as (app, window):
        exercise(app.pid, window, port, args.cycles, args.idle_seconds)
        recovery.close(app)
    print("PASS Browser isolation, peer close, process retirement and cold reopen")

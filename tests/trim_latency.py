"""Measure BloodEdit key-to-pixel time during glibc window cleanup and ordinary idle."""
import argparse
from pathlib import Path
import select
import socket
from statistics import median
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

INTERVAL = struct.Struct("=QQ")  # CLOCK_MONOTONIC nanoseconds from trim_observer.c


def pair_count(args):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=int, nargs="?", default=6)
    count = parser.parse_args(args).pairs
    if not 1 <= count <= 60:
        parser.error("Use 1–60 pairs")
    return count


def overlaps(begin, end, key, confirmed, visible):
    # The observer's wakeup precedes the call. A wakeup alone proves nothing.
    return begin < key < confirmed < end < visible


def summarize(pairs):
    idle, during, duration = zip(*pairs)
    delta = [b - a for a, b, _ in pairs]
    return median(idle), median(during), median(duration), median(delta), max(delta)


def exercise(first, observer, count):
    import desktop as ui
    import recovery
    import window_lifecycle as windows
    import x11_echo

    original = ui.SOURCE.read_bytes()
    draft = windows.DRAFT
    recovery.edit(ui.SOURCE.name, draft)
    path = recovery.checkpoint("dirty editor", lambda tabs: recovery.draft(tabs, draft))
    editor, = recovery.snapshot(path)

    def verify(text):
        def ready():
            tab, = recovery.snapshot(path)
            return (tab["id"] == editor["id"] and tab["window"] == 1 and tab["dirty"]
                    and tab["draft"] == text and tab["anchor"] == tab["caret"] == len(text.encode()))
        ui.wait("same unsaved editor, text and caret", ready)
        assert ui.SOURCE.read_bytes() == original, "Probe saved the editor"

    def quiet():
        assert not select.select([observer], [], [], 0)[0], "Unexpected cleanup outside the timed move"

    def probe(moving):
        quiet()
        if moving:
            windows.detach(first)
            windows.close_detached(first)
        else:
            recovery.copy_all(draft)
        ui.key("Right")
        ready = time.monotonic_ns()
        verify(draft)
        assert ui.windows() == [first]
        assert ui.x("getactivewindow") == ui.x("getwindowfocus", "-f") == first
        quiet()
        if moving:
            if observer.recv(2) != b"T":
                raise AssertionError("Expected a cleanup start notification")
        else:
            time.sleep(max(0, 5 - (time.monotonic_ns() - ready) / 1e9))
        key, confirmed, visible = echo(confirm=True)
        elapsed = (visible - key) / 1e6
        print(f"  {'move' if moving else 'idle'}: {(key - ready) / 1e9:.3f} s wait, "
              f"XSync {(confirmed - key) / 1e6:.3f} ms, echo {elapsed:.3f} ms")
        duration = None
        if moving:
            # Receive one extra byte so a malformed longer datagram also fails.
            begin, end = INTERVAL.unpack(observer.recv(INTERVAL.size + 1))
            print(f"  From trim start: key {(key - begin) / 1e6:.3f} ms, "
                  f"XSync {(confirmed - begin) / 1e6:.3f} ms, return {(end - begin) / 1e6:.3f} ms, "
                  f"echo {(visible - begin) / 1e6:.3f} ms")
            if overlaps(begin, end, key, confirmed, visible):
                duration = (end - begin) / 1e6
        quiet()
        verify(draft + "x")
        echo(delete=True)
        verify(draft)
        recovery.copy_all(draft)
        quiet()
        return elapsed, duration

    ui.key("Right")
    verify(draft)
    ui.evidence(first, "01-editor")
    pairs = []
    with x11_echo.calibrated(first, ui.screen, "Editor", "BloodEdit", 260) as (echo, width, height):
        print(f"BloodEdit X11 echo, {width}×{height} px, requested pairs {count}")
        for attempt in range(1, count + 3):
            print(f"Attempt {attempt}")
            if len(pairs) % 2 == 0:
                idle, _ = probe(False)
                during, duration = probe(True)
            else:
                during, duration = probe(True)
                idle, _ = probe(False)
            if duration is None:
                print("  Excluded pair without confirmed overlap")
                continue
            pairs.append((idle, during, duration))
            if len(pairs) == count:
                break
    assert len(pairs) == count, f"Only {len(pairs)}/{count} pairs had confirmed overlap"
    idle, during, duration, delta, worst = summarize(pairs)
    print(f"Confirmed pairs {count}, excluded {attempt - count}. Median in ms: idle {idle:.3f}, "
          f"during {during:.3f}, trim {duration:.3f}. Paired change {delta:+.3f} ms median, "
          f"{worst:+.3f} ms max")
    ui.evidence(first, "02-returned")
    ui.key("ctrl+s")
    ui.wait("explicit save of returned draft", lambda: ui.SOURCE.read_bytes() == draft.encode())


if __name__ == "__main__":
    import desktop as ui
    import recovery

    count = pair_count(sys.argv[3:])
    reader, writer = socket.socketpair(type=socket.SOCK_DGRAM)
    with reader, writer, ui.workspace() as (log, _):
        reader.settimeout(9)
        with recovery.launch(log, trim_fd=writer.fileno()) as (app, first):
            writer.close()
            exercise(first, reader, count)
            recovery.close(app)
    print("PASS confirmed cleanup overlap and preserved editor")

"""Diagnostic Linux thread samples around the desktop's process-level CPU test."""

from contextlib import contextmanager
import os
from pathlib import Path
import time
from typing import NamedTuple


class Task(NamedTuple):
    name: str
    ticks: int
    runtime_ns: int
    slices: int


def snapshot(tasks):
    rows = {}
    unavailable = 0
    try:
        entries = list(tasks.iterdir())
    except OSError:
        return None
    for entry in entries:
        try:
            # The last ')' ends comm, which may contain spaces and parentheses.
            head, tail = (entry / "stat").read_text(errors="replace").rsplit(")", 1)
            name = head.split("(", 1)[1]
            fields = tail.split()
            key = (int(entry.name), int(fields[19]))  # TID and start time
            ticks = int(fields[11]) + int(fields[12])
        except (OSError, ValueError, IndexError):
            unavailable += 1
            continue
        try:
            runtime, _, slices = map(int, (entry / "schedstat").read_text().split())
        except (OSError, ValueError):
            runtime = slices = 0
        rows[key] = Task(name, ticks, runtime, slices)
    return rows, unavailable


def report(pid, before, after, elapsed):
    if before is None or after is None:
        print("  Desktop thread counters unavailable")
        return
    first, missed_start = before
    last, missed_end = after
    shared = first.keys() & last.keys()
    print(f"  Desktop threads over {elapsed:.2f} s: {len(shared)} matched, "
          f"{len(first) - len(shared)} start-only, {len(last) - len(shared)} end-only, "
          f"{missed_start + missed_end} unreadable")
    lines = []
    for key in shared:
        tid, _ = key
        a, b = first[key], last[key]
        # schedstat may be absent or disabled. Never mix sources across endpoints.
        if a.slices > 0 and b.slices >= a.slices and b.runtime_ns >= a.runtime_ns:
            seconds = (b.runtime_ns - a.runtime_ns) / 1e9
            detail = f"{b.slices - a.slices} timeslices"
        else:
            seconds = (b.ticks - a.ticks) / os.sysconf('SC_CLK_TCK')
            detail = "stat ticks, schedstat unavailable"
        label = "main" if tid == pid else "worker"
        lines.append((tid != pid, -seconds, tid,
                      f"    {label} {tid} {b.name!r}: {seconds * 100 / elapsed:.3f}% of one core, {detail}"))
    # Always show the main thread, then the busiest individual workers.
    for *_, line in sorted(lines)[:5]:
        print(line)


@contextmanager
def profile(pid):
    # Use task/PID/stat for the main thread. PID/stat includes every thread.
    tasks = Path(f"/proc/{pid}/task")
    before = snapshot(tasks)
    start = time.monotonic()
    yield
    after = snapshot(tasks)
    report(pid, before, after, time.monotonic() - start)

"""Time ten new desktop processes restoring one saved chat on a running host."""
import json
from pathlib import Path
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import recovery
import stress_history


DRAFT = "Saved draft"
# The last reply and the input line in the default 1200 x 780 window.
REPLY = (367, 500, 871, 611)
FIELD = (370, 684, 520, 711)


def saved(text):
    def matches(tabs):
        if len(tabs) != 1:
            return False
        tab = tabs[0]
        return (tab["app"] == "chat" and tab.get("started") and tab.get("draft") == text
                and tab.get("anchor") == tab.get("caret") == len(text))
    return recovery.checkpoint("saved chat, draft and caret", matches)


def seed(log):
    stress_history.install()
    with recovery.launch(log) as (app, w):
        ui.key("ctrl+n")
        time.sleep(.25)
        stress_history.submit(0)
        stress_history.inspect(1)
        ui.type_text(DRAFT)
        saved(DRAFT)
        before = ui.evidence(w, "seed")
        reply = before.crop(REPLY)
        assert reply.convert("L").getextrema()[1] > 170, "Empty reference reply"
        ui.key("x")
        saved(DRAFT + "x")
        echo = ui.screen(w).crop(FIELD)
        assert before.crop(FIELD) != echo, "Empty reference echo"
        ui.key("BackSpace")
        path = saved(DRAFT)
        recovery.close(app)
    return path, reply, echo


def observe(app, label, check):
    # Keep the ordinary smoke driver's 100 ms sleeps out of the timed path.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        assert app.poll() is None, "Desktop exited before accepting input"
        result = check()
        if result:
            return result
        time.sleep(.01)
    raise AssertionError(f"Timed out waiting for {label}")


def launch(log, reply, echo):
    assert not ui.windows()
    start = time.monotonic()
    with ui.client(log) as app:
        w = observe(app, "window", lambda: next(iter(ui.windows()), None))
        ui.x("windowactivate", "--sync", w)
        observe(app, "saved reply", lambda: ui.screen(w).crop(REPLY) == reply)
        loaded = time.monotonic()
        ui.x("key", "--delay", "1", "x")
        observe(app, "composer echo", lambda: ui.screen(w).crop(FIELD) == echo)
        elapsed = time.monotonic() - start
        # Verify the exact edit independently, then restore the same input
        # and caret for the next launch. Neither wait counts toward startup.
        saved(DRAFT + "x")
        ui.key("BackSpace")
        saved(DRAFT)
        recovery.close(app)
        ui.wait("closed client", lambda: w not in ui.windows())
    return loaded - start, elapsed


def main():
    with ui.workspace() as (log, _):
        path, reply, echo = seed(log)
        runtime, = ui.STATE.glob("workspaces/*/userdata/server-runtime.json")
        server = json.loads(runtime.read_text())["pid"]
        session = recovery.snapshot(path)[0]["key"]
        times = []
        for n in range(10):
            loaded, elapsed = launch(log, reply, echo)
            assert json.loads(runtime.read_text())["pid"] == server, "Host restarted"
            assert recovery.snapshot(path)[0]["key"] == session, "Saved thread changed"
            times.append(elapsed)
            print(f"Launch {n+1:2d}  saved reply {loaded:.3f}s  composer echo {elapsed:.3f}s")
        assert recovery.STAND_IN.read_text().count('"method":"turn/completed"') == 1
        print(f"10 fresh local clients, warm host, median time to composer echo {median(times):.3f}s")
    print("PASS startup")


if __name__ == "__main__":
    main()

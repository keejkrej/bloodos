"""Populate managed chat sessions exclusively through the offline provider."""

import json
from pathlib import Path
import subprocess as sp
import time

import desktop as ui


def install():
    # desktop.main validates the disposable test root before running the scenario.
    fixture = ui.PROJECT.parent / "bin" / "stand-in.mjs"
    assert fixture.is_file() and not fixture.is_symlink()
    prefix, _, tail = fixture.read_text().partition("async function turn(")
    assert tail and "readline.createInterface" in tail
    # The pinned fixture only supports a single session. Give each process
    # distinct provider thread, turn and item IDs for the concurrent run.
    prefix = prefix.replace('"stand-in-thread"', '"stand-in-thread-" + process.pid')
    prefix = prefix.replace("stand-in-turn-", "stand-in-turn-${process.pid}-")
    # Model a successful, persistent text-only conversation. The default
    # provider otherwise rejects thread/name/set as an unsupported method.
    prefix = prefix.replace('historyMode: "paginated"', 'ephemeral: false, historyMode: "paginated"')
    prefix = prefix.replace('  "thread/start":', '  "thread/name/set": () => ({}),\n  "thread/start":')
    turn = Path(__file__).with_name("stress_turn.mjs").read_text()
    fixture.write_text(prefix + turn + "\n" + tail[tail.index("readline.createInterface"):])


def submit(n):
    ui.type_text(f"Inspect fixture {n}")
    ui.key("Return")
    log = Path.home() / "stand-in.log"
    ui.wait("completed offline history", lambda: log.is_file() and
            log.read_text().count('"method":"turn/completed"') >= n + 1, timeout=15)
    time.sleep(.45)


def inspect(count):
    # A shorter projection would silently lower the load during the benchmark.
    def query(*requests):
        frames = "".join(json.dumps({**r, "id": n+1}) + "\n" for n, r in enumerate(requests))
        cmd = ["node", ui.ROOT / "out/host/client.mjs", "--workspace", ui.PROJECT, "--read-only"]
        out = sp.check_output(cmd, input=frames, text=True, cwd=ui.PROJECT, timeout=20)
        return [json.loads(line) for line in out.splitlines()]

    listing = query({"op": "sessions.list"})
    rows = next(r["chats"] for r in listing if r.get("op") == "sessions.list")
    assert len(rows) == count
    replies = query(*({"op": "chat.attach", "session": row["session"]} for row in rows))
    histories = {r["session"]: r for r in replies if r.get("event") == "chat.state"}
    assert len(histories) == count
    prompts = {f"Inspect fixture {n}" for n in range(count)}
    body = "The importer accepts user names and correctly trims malformed rows. " * 4
    for session, chat in histories.items():
        assert chat["status"] == "idle", (session, chat["status"])
        rows = chat["messages"]
        assert len(rows) == 100, f"{session} delivered {len(rows)} of 100 messages"
        assert rows[0]["role"] == "user" and rows[0]["text"] in prompts, (session, rows[0])
        prompts.remove(rows[0]["text"])
        for i, row in enumerate(rows[1:], 1):
            expected = f"Offline message {i}\n{body}"
            assert row["role"] == "assistant" and row["text"] == expected, (session, i, row)
    print(f"{count} offline chats, verified 100 settled messages each")

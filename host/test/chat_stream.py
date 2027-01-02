"""Duplicate, skip and delay real chat updates inside the private X11 harness."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import desktop as ui
import recovery

HOME = Path.home()
HISTORY = ("A previous line of the private transcript. " * 780)[:32768]
CHUNKS = [f"Section {i}. " + ("Test the native chat stream. " * 72) + f"End {i}.\n" for i in range(16)]
SUFFIX = "Declined. No command ran."
PROMPT = "Stream a reply"
DRAFT = "Keep this local draft"
ADDED = "  Café au lait  "
ORIGINAL = f"Hello\n{ADDED}\nCheers\n"


def stage(name):
    def ready():
        if (HOME / "failure").exists():
            raise AssertionError((HOME / "failure").read_text())
        return (HOME / name).exists()
    ui.wait(name, ready, timeout=16)


def check_copy(w, text, y=642):
    # Long answers always put Copy reply at the bottom of the viewport.
    recovery.reset_clipboard()

    def copied():
        ui.x("mousemove", "--window", w, 380, y, "click", 1)
        return sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3) == text.encode()
    ui.wait("exact reply in clipboard", copied)


def saved_draft(text, *, selected=False):
    def matches(tabs):
        if not tabs:
            return False
        tab, = tabs
        end = len(text.encode())
        return (tab["started"] and tab["draft"] == text and tab["caret"] == end
                and tab["anchor"] == (0 if selected else end))
    recovery.checkpoint(f"draft with {len(text)} characters, selected={selected}", matches)


def review_pending(w):
    # With no links to visit, reverse traversal should return to the request.
    history = (380, 120, 1020, 480)
    messages = ui.screen(w).crop(history)
    ui.x("mousemove", "--window", w, 1025, 735, "click", 1)  # View changes
    stage("diff")
    (HOME / "diff").unlink()
    ui.wait("empty review", lambda: ui.screen(w).crop(history) != messages)
    ui.x("mousemove", "--window", w, 400, 698, "click", 1)
    recovery.copy_all(DRAFT)
    ui.key("shift+Tab")
    ui.evidence(w, "01-pending-review")
    ui.key("Return")

    def returned():
        if (HOME / "failure").exists():
            raise AssertionError((HOME / "failure").read_text())
        return ui.screen(w).crop(history) == messages
    ui.wait("review request returned to conversation", returned)
    assert not (HOME / "decisions").exists() and not (HOME / "navigation").exists()


def diff_navigation(w):
    def click(x, y):
        ui.x("mousemove", "--window", w, x, y, "click", 1)

    header = (400, 76, 482, 96)
    before = ui.screen(w).crop(header)
    click(1025, 735)  # View changes
    stage("diff")
    ui.wait("diff displayed", lambda: ui.screen(w).crop(header) != before)
    diff = ui.evidence(w, "03-diff").crop(header)
    click(470, 84)  # greeting.txt
    stage("held-read")
    ui.key("ctrl+shift+t")
    stage("released-read")
    path = recovery.checkpoint("terminal after late read", lambda tabs: any(t["app"] == "terminal" for t in tabs))
    assert sorted(t["app"] for t in recovery.snapshot(path)) == ["chat", "terminal"]
    # A slow shell can still be attaching when the checkpoint lands. Wait
    # for the bright fixture prompt beyond the initial cursor position.
    ui.wait("terminal prompt", lambda: ui.screen(w).crop((280, 68, 340, 81)).getextrema()[0][1] > 200)
    ui.evidence(w, "04-terminal")
    ui.type_text("touch focused")
    ui.key("Return")
    ui.wait("terminal retained keyboard focus", (ui.PROJECT / "focused").exists)

    def editing():
        state = json.loads(path.read_text())
        return any(t["id"] == state["windows"][0]["active"] and t["path"] == ui.SOURCE.name
                   for t in state["tabs"])

    def reopen(y, selected, existing=None):
        click(90, 236)  # Chat
        ui.wait("back to diff", lambda: ui.screen(w).crop(header) == diff)
        ui.wait("left editor", lambda: not editing())
        click(470, y)
        ui.wait("active editor", editing)
        state = json.loads(path.read_text())
        window, = state["windows"]
        editor, = [t for t in state["tabs"] if t["app"] == "editor"]
        assert not window["secondary"] and window["active"] == editor["id"]
        if existing is not None:
            assert editor["id"] == existing
        ui.set_clipboard(b"sentinel")
        ui.key("ctrl+c")
        ui.wait(f"selection {selected!r} from diff", lambda: ui.clipboard() == selected.encode())
        return editor["id"]

    added_y = 168  # The added line after context and a deletion.
    editor = reopen(added_y, ADDED)
    notice = (380, 730, 780, 758)
    clear = ui.evidence(w, "05-line").crop(notice)
    recovery.copy_all(ORIGINAL)
    ui.key("Right")
    ui.type_text("x")
    ui.key("shift+Left")
    reopen(84, "x", editor)  # The file header preserves the selection.
    reopen(added_y, ADDED, editor)

    # A prefix match against an edited line must leave the live selection alone.
    ui.key("Right")
    ui.type_text("z")
    ui.key("shift+Left")
    reopen(added_y, "z", editor)
    ui.wait("stale line notice", lambda: ui.screen(w).crop(notice) != clear)
    ui.evidence(w, "06-stale")
    recovery.copy_all(ORIGINAL.replace(ADDED, ADDED + "z") + "x")
    ui.key("ctrl+z")
    reopen(added_y, ADDED, editor)
    ui.wait("stale notice cleared", lambda: ui.screen(w).crop(notice) == clear)
    ui.key("ctrl+z")
    recovery.copy_all(ORIGINAL)
    assert ui.SOURCE.read_bytes() == ORIGINAL.encode()
    print("PASS diff links kept terminal focus, selected exact lines and preserved stale edits")


def scenario(log):
    with recovery.launch(log) as (app, w):
        recovery.new_draft("Seed the thread")
        ui.key("Return")
        stage("seeded")
        saved_draft("")  # An accepted, unedited draft should clear.
        recovery.close(app)
    with recovery.launch(log) as (app, w):
        stage("chat.attach")
        check_copy(w, HISTORY)
        # Compare the native Working… / Build indicator away from the caret.
        mode = (407, 729, 486, 747)
        idle = ui.screen(w).crop(mode)
        ui.x("mousemove", "--window", w, 400, 698, "click", 1)
        ui.type_text(PROMPT)
        ui.key("Return")
        stage("held-send")
        ui.wait("running status", lambda: ui.screen(w).crop(mode) != idle)
        # Clear and retype the very same bytes while the real receipt is held.
        recovery.copy_all(PROMPT)
        saved_draft(PROMPT, selected=True)
        ui.key("BackSpace")
        saved_draft("")
        ui.type_text(PROMPT)
        saved_draft(PROMPT)
        (HOME / "draft-ready").touch()
        stage("chat.send")
        stage(f"projected-{len(CHUNKS) - 2}")
        # Reading the later answer proves the client consumed the receipt.
        check_copy(w, "".join(CHUNKS[:-1]))
        ui.x("mousemove", "--window", w, 400, 698, "click", 1)
        recovery.copy_all(PROMPT)
        saved_draft(PROMPT, selected=True)
        ui.type_text(DRAFT)
        recovery.copy_all(DRAFT)
        running = ui.screen(w).crop(mode)
        assert running != idle
        (HOME / "prefix-checked").touch()
        stage("late")

        def approval_visible():
            r, _, b = ui.screen(w).getpixel((988, 630))  # Allow once
            return b > r + 100
        ui.wait("pending approval after late frame", approval_visible)
        check_copy(w, "".join(CHUNKS), 508)
        assert ui.evidence(w, "01-recovered").crop(mode) == running
        review_pending(w)
        assert approval_visible()
        (HOME / "denying").touch()
        ui.x("mousemove", "--window", w, 940, 640, "click", 1)  # Deny
        stage("finished")
        check_copy(w, "".join(CHUNKS) + SUFFIX)
        ui.wait("idle status", lambda: ui.screen(w).crop(mode) == idle)
        assert not approval_visible()
        ui.x("mousemove", "--window", w, 400, 698, "click", 1)
        recovery.copy_all(DRAFT)
        ui.evidence(w, "02-finished")
        diff_navigation(w)
        recovery.close(app)


def check_traffic():
    # Only the delayed request and the first successful open read from the host.
    assert (HOME / "navigation").read_text().splitlines() == ["file.read", "file.read"]
    # Keep both chat.send attempts (seed and reply) in the replay check.
    seed, *requests = (HOME / "requests").read_bytes().splitlines(keepends=True)
    delivered = (HOME / "delivered").read_bytes().splitlines(keepends=True)
    calls = list(map(json.loads, requests))
    frames = list(map(json.loads, delivered))
    assert json.loads(seed)["op"] == "chat.send"
    assert [r["op"] for r in calls] == ["chat.attach", "chat.send", "chat.attach", "chat.approve"]
    assert calls[0]["chatDeltas"] and calls[1]["chatDeltas"] and not calls[2]["chatDeltas"]
    assert {r["session"] for r in calls + frames} == {json.loads(seed)["session"]}
    assert (HOME / "turns").read_text() == "tt" and (HOME / "decisions").read_text() == "d"
    assert [f["id"] for f in frames if f.get("ok")] == [r["id"] for r in calls]
    sent = next(i for i, f in enumerate(frames) if f.get("id") == calls[1]["id"])
    assert frames[sent]["op"] == "chat.send" and frames[sent + 1]["event"] == "chat.delta"

    states = [f for f in frames if f.get("event") == "chat.state"]
    initial, recovered, final = states[0], states[1], states[-1]
    assert initial["sequence"] == 1 and all("sequence" not in f for f in states[1:])
    assert recovered["status"] == "running" and len(recovered["approvals"]) == 1
    assert calls[3]["requestId"] == recovered["approvals"][0]["requestId"] and not calls[3]["allow"]
    assert final["status"] == "idle" and not final["approvals"]
    prompt = ["Seed the thread", HISTORY, PROMPT]
    assert [m["text"] for m in recovered["messages"]] == prompt + ["".join(CHUNKS)]
    assert [m["text"] for m in final["messages"]] == prompt + ["".join(CHUNKS) + SUFFIX]

    # Validate that the fault happened on distinct numbered updates.
    deltas = [f for f in frames if f.get("event") == "chat.delta"]
    assert sum(f["append"] == CHUNKS[1] for f in deltas) == 2
    gap, late = deltas[-2:]
    assert gap["approvals"] and late["append"] == CHUNKS[-1]
    assert gap["sequence"] == late["sequence"] + 1 == deltas[-3]["sequence"] + 2
    receipt = next(f for f in frames if f.get("id") == calls[2]["id"])
    assert frames.index(gap) < frames.index(recovered) < frames.index(receipt) < frames.index(late)

    # Compare one copy of each actual content delta against a full UTF-8
    # snapshot of that same update, excluding the gap, approval and recovery.
    sizes = {}
    for frame, raw in zip(frames, delivered):
        if frame.get("event") == "chat.delta":
            part = frame["append"] or (frame["messages"] and frame["messages"][-1]["text"])
            if part in CHUNKS:
                sizes[part] = len(raw)
    assert list(sizes) == CHUNKS
    snapshot_bytes = 0
    for i in range(len(CHUNKS)):
        snapshot = dict(recovered, approvals=[], messages=recovered["messages"][:-1] +
                        [{"role": "assistant", "text": "".join(CHUNKS[:i + 1])}])
        snapshot_bytes += len(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()) + 1
    print(f"{len(sizes)} unique reply updates: {sum(sizes.values())} delta bytes vs {snapshot_bytes} modeled full bytes")
    print("Reopened chat JSONL bytes including injected traffic:",
          sum(map(len, requests)), "sent,", sum(map(len, delivered)), "received,",
          len(delivered[frames.index(recovered)]), "in the recovery snapshot,",
          "subsequent full updates:", len(states) - 2)
    print("PASS populated chat, one scoped reattach, exact replies and draft, no replay")


with ui.workspace() as (log, _):
    os.environ["BLOODOS_CLIENT"] = str(Path(__file__).with_suffix(".mjs"))
    ui.SOURCE.write_text(ORIGINAL)
    (HOME / "stream.json").write_text(json.dumps(dict(history=HISTORY, chunks=CHUNKS, suffix=SUFFIX, added=ADDED)))
    scenario(log)
    check_traffic()

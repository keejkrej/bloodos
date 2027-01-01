"""Restart real native clients against a private checkout and offline provider."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui


STORE = Path.home() / ".local/state/bloodos/device"
DRAFT = "Review the CSV import"
FOLLOWUP = "Add tests for blank rows"
EDITOR = "Edit preserved after crash"
CONFLICT = "A conflicting local draft"
EXTERNAL = "Change from another client"
STAND_IN = Path.home() / "stand-in.log"
ANSWER = "The stand-in ran its command (one two)."
APP_ROWS = (0, 170, 230, 570)
DIALOG_TITLE = (335, 140, 860, 178)


class Preview(ui.Preview):
    visits = 0

    def do_GET(self):
        if self.path.startswith("/private"):
            Preview.visits += 1
        super().do_GET()


def checkpoint(label, matches):
    def poll():
        for path in STORE.glob("*.json"):
            state = json.loads(path.read_text())
            if matches(state["tabs"]):
                return path
    return ui.wait(label, poll)


def draft(tabs, text):
    return any(t.get("draft") == text for t in tabs)


def snapshot(path):
    return json.loads(path.read_text())["tabs"]


def online(w):
    # Green status dot in the default window. A previous client may already
    # have populated the credentials directory, even while this one is offline.
    red, green, blue = ui.screen(w).getpixel((27, 756))
    return green > max(red, blue) + 32


@contextmanager
def launch(log, project=ui.PROJECT, *args, read_only=False, trim_fd=None):
    before = set(ui.windows())
    with ui.client(log, project, *args, read_only=read_only, trim_fd=trim_fd) as app:
        def opened():
            assert app.poll() is None, "Desktop exited before mapping a window"
            return next(iter(set(ui.windows()) - before), None)
        w = ui.wait("new client", opened)
        ui.focus(w)
        ui.x("mousemove", "--window", w, 700, 480)
        ui.wait("connected host", lambda: online(w))
        time.sleep(.4)
        yield app, w
        ui.wait("closed client", lambda: w not in ui.windows())


def reset_clipboard():
    # A previous process may have exported the same text. Require a new copy.
    sp.run(["xclip", "-selection", "clipboard", "-i"], input=b"sentinel", check=True,
           stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3)


def copy_all(expected):
    reset_clipboard()
    ui.check_clipboard(expected.encode())


def close(app):
    ui.key("ctrl+shift+q")
    assert app.wait(timeout=5) == 0


def crash(app):
    app.kill()
    assert app.wait(timeout=5) < 0


def new_draft(text):
    ui.key("ctrl+n")
    time.sleep(.25)
    ui.type_text(text)
    copy_all(text)


def edit(name, text):
    ui.command("open file")
    ui.type_text(name)
    time.sleep(.4)
    ui.key("Return")
    time.sleep(.5)
    ui.key("ctrl+a")
    ui.type_text(text)
    copy_all(text)


def reconnect(app, w):
    # Drop only the UI relay for this test instance. The host and shell survive.
    def relay():
        for pid in ui.children(app.pid):
            try:
                args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except FileNotFoundError:
                continue
            if bytes(ui.ROOT / "out/host/client.mjs") in args and bytes(ui.PROJECT) in args:
                return pid
    pid = ui.wait("private relay", relay)
    os.kill(pid, signal.SIGTERM)
    ui.wait("relay exit", lambda: relay() != pid)
    ui.wait("disconnection", lambda: not online(w))
    ui.command("reconnect workspace")
    ui.wait("replacement relay", relay)
    ui.wait("reconnected host", lambda: online(w))
    time.sleep(.4)


def clean_restart(log):
    with launch(log) as (app, w):
        blank = ui.screen(w).crop(APP_ROWS)
        new_draft(DRAFT)
        ui.evidence(w, "01-initial-draft")
        path = checkpoint("initial chat draft on private disk", lambda tabs: draft(tabs, DRAFT))
        assert not path.stat().st_mode & 0o077 and not path.parent.stat().st_mode & 0o077
        # Copy selected the whole draft. Move the caret without editing.
        ui.key("Right")
        ui.key("Left")
        close(app)
        chat, = snapshot(path)
        assert chat["anchor"] == chat["caret"] == len(DRAFT) - 1
    return path, blank


def followup_selection(tabs, anchor, caret):
    return any(t["draft"] == FOLLOWUP and (t["anchor"], t["caret"]) == (anchor, caret) for t in tabs)


def populate_and_kill(log, port, path):
    with launch(log) as (app, w):
        ui.type_text("x")
        copy_all(DRAFT[:-1] + "x" + DRAFT[-1])
        ui.type_text(DRAFT)
        copy_all(DRAFT)
        ui.evidence(w, "02-normal-restart")
        ui.key("Return")
        ui.wait("one offline turn", lambda: STAND_IN.exists() and ANSWER in STAND_IN.read_text(), timeout=20)
        time.sleep(.5)
        ui.type_text(FOLLOWUP)
        copy_all(FOLLOWUP)
        ui.key("Right")
        ui.key("shift+Left")
        end = len(FOLLOWUP)
        ui.wait("backward chat selection", lambda: followup_selection(snapshot(path), end, end - 1))

        ui.key("ctrl+t")
        time.sleep(.25)
        ui.type_text(f"http://127.0.0.1:{port}/private?secret=fixture")
        ui.key("Return")
        ui.wait("local preview", lambda: Preview.visits == 1 and
                ui.screen(w).getpixel((850, 600)) == (237, 242, 247))
        ui.command("new terminal")
        time.sleep(.8)
        ui.type_text("alias restoretest='touch resumed' && echo once >> count")
        ui.key("Return")
        ui.wait("shell command", (ui.PROJECT / "count").exists)

        edit(ui.MODULE.name, EDITOR)
        edit(ui.SOURCE.name, CONFLICT)
        ui.command(DRAFT)
        ui.type_text("x")
        copy_all(FOLLOWUP[:-1] + "x")
        ui.type_text(FOLLOWUP)
        copy_all(FOLLOWUP)
        ui.key("Left")
        ui.key("shift+Right")

        def complete(tabs):
            return (len(tabs) == 5 and draft(tabs, EDITOR) and draft(tabs, CONFLICT) and followup_selection(tabs, 0, 1)
                    and sum(t.get("dirty", False) for t in tabs) == 2)

        assert checkpoint("two hidden dirty editors and follow-up", complete) == path
        # No URL, page title, terminal command, chat transcript or saved file bodies.
        raw = path.read_text()
        for private in ("secret=fixture", "Import contacts", "alias restoretest", ANSWER, "const PREVIEW_LIMIT"):
            assert private not in raw, "Checkpoint contains private session history"
        ui.evidence(w, "03-before-crash")
        crash(app)


def check_private_launch(log, path, blank):
    previous = path.read_bytes()
    with launch(log, ui.PROJECT, "--fresh") as (app, w):
        assert ui.evidence(w, "04-fresh").crop(APP_ROWS) == blank
        new_draft("Private session")
        close(app)
    assert path.read_bytes() == previous, "Fresh launch replaced the previous layout"
    with launch(log, ui.PROJECT, "--fresh", read_only=True) as (app, w):
        ui.key("ctrl+shift+t")
        time.sleep(.4)
        assert ui.screen(w).crop(APP_ROWS) == blank, "Read-only client opened a terminal"
        new_draft("Read only message")
        ui.key("Return")
        time.sleep(.4)
        copy_all("Read only message")
        edit(ui.SOURCE.name, "Read only local changes")
        ui.key("ctrl+s")
        time.sleep(.5)
        assert ui.SOURCE.read_text() == "Hello\n"
        ui.evidence(w, "05-read-only")
        # If saving becomes unavailable, its hit area must not turn into Discard.
        ui.key("ctrl+w")
        ui.wait("read-only close prompt", lambda: ui.screen(w).crop(DIALOG_TITLE).getextrema()[0][1] > 170)
        prompt = ui.evidence(w, "05-read-only-close").crop(DIALOG_TITLE)
        ui.x("mousemove", "--window", w, 825, 221, "click", 1)
        time.sleep(.3)
        assert ui.screen(w).crop(DIALOG_TITLE) == prompt, "Clicking unavailable Save dismissed the prompt"
        ui.key("Escape")
        time.sleep(.2)
        copy_all("Read only local changes")
        crash(app)
    assert path.read_bytes() == previous


def reload_confirmation(w, path):
    def editor():
        return next(t for t in snapshot(path) if t["path"] == ui.SOURCE.name)

    def click(x, y):
        ui.x("mousemove", "--window", w, x, y, "click", 1)

    # Look for Discard text over empty space on the first line. Its background
    # changes when focus moves between the button and the code pane.
    button = (1115, 106, 1180, 132)

    def visible(image):
        return image.crop(button).getextrema()[0][1] > 170

    click(654, 113)
    ui.key("ctrl+a")
    ui.type_text("First draft")
    ui.wait("first draft", lambda: editor()["draft"] == "First draft")
    click(1104, 78)  # Reload
    ui.wait("discard prompt", lambda: visible(ui.screen(w)))
    ui.evidence(w, "08-reload")
    click(654, 150)  # Refocus the editor below the prompt.
    ui.key("ctrl+a")
    newer = "New unsaved edit"
    ui.type_text(newer)
    ui.wait("newer draft", lambda: editor()["draft"] == newer)
    assert editor()["anchor"] == len(newer)
    stale = visible(ui.evidence(w, "08-newer-draft"))
    click(1150, 118)  # Former Discard position
    click(654, 113)
    copy_all(newer)
    assert not stale, "Stale Discard button still visible"
    ui.wait("retained draft selection", lambda: editor()["anchor"] == 0)
    saved = editor()
    assert saved["dirty"] and saved["draft"] == newer and saved["caret"] == len(newer)
    assert ui.SOURCE.read_text() == CONFLICT

    click(1104, 78)
    ui.wait("fresh discard prompt", lambda: visible(ui.screen(w)))
    click(1150, 118)
    ui.wait("confirmed discard", lambda: not editor()["dirty"])
    assert editor()["draft"] == ""
    click(654, 113)
    copy_all(CONFLICT)
    assert ui.SOURCE.read_text() == CONFLICT


def restore(log, path):
    ui.SOURCE.write_text(EXTERNAL)
    with launch(log) as (app, w):
        ui.set_clipboard(b"sentinel")
        ui.key("ctrl+c")
        ui.wait("chat selection after crash", lambda: ui.clipboard() == FOLLOWUP[:1].encode())
        ui.key("shift+Left")
        ui.wait("forward selection collapsed to start", lambda: followup_selection(snapshot(path), 0, 0))
        copy_all(FOLLOWUP)
        ui.evidence(w, "06-restored")
        with launch(log) as (other, second):
            new_draft("Concurrent session")
            ui.evidence(second, "07-concurrent")
            time.sleep(2.2)
            crash(other)
        preserved = snapshot(path)
        assert draft(preserved, FOLLOWUP) and not draft(preserved, "Concurrent session")
        ui.focus(w)
        reconnect(app, w)
        copy_all(FOLLOWUP)

        ui.command(ui.MODULE.name)
        copy_all(EDITOR)
        ui.key("ctrl+s")
        ui.wait("unchanged baseline still writable", lambda: ui.MODULE.read_text() == EDITOR)
        ui.command(ui.SOURCE.name)
        copy_all(CONFLICT)
        ui.key("ctrl+s")
        time.sleep(.6)
        assert ui.SOURCE.read_text() == EXTERNAL
        ui.evidence(w, "08-conflict")
        ui.x("mousemove", "--window", w, 1140, 118, "click", 1)  # View disk
        time.sleep(.3)
        ui.evidence(w, "08-disk")
        ui.x("mousemove", "--window", w, 1140, 118, "click", 1)  # Keep draft
        time.sleep(.3)
        assert ui.SOURCE.read_text() == EXTERNAL, "Conflict choice wrote before Save"
        ui.key("ctrl+s")
        ui.wait("explicit conflict resolution", lambda: ui.SOURCE.read_text() == CONFLICT)
        assert checkpoint("saved text removed from checkpoint", lambda tabs:
                          draft(tabs, FOLLOWUP) and not draft(tabs, CONFLICT) and not draft(tabs, EDITOR)) == path
        reload_confirmation(w, path)

        terminal = next(t for t in snapshot(path) if t["app"] == "terminal")
        ui.command(f"Terminal {terminal['id']}")
        ui.type_text("restoretest")
        ui.key("Return")
        ui.wait("reattached shell retained its alias", (ui.PROJECT / "resumed").exists)
        assert (ui.PROJECT / "count").read_text() == "once\n", "Command replayed"
        assert STAND_IN.read_text().count(ANSWER) == 1, "Agent request replayed"
        assert Preview.visits == 1, "Browser navigated on restore"
        ui.evidence(w, "09-reattached")
        crash(app)


def primary(w):
    # Both Save and Retry have a blue primary button in this position.
    red, _, blue = ui.screen(w).getpixel((800, 221))
    return blue > red + 64


def window_crash(log, blank):
    project = ui.PROJECT.parent / "windows"
    project.mkdir()
    sp.run(["git", "init", "-q"], cwd=project, check=True)
    file = project / "notes.txt"
    file.write_text("Original")
    text, peer, hidden = "Revised notes", "Detached unsent chat", "Hidden draft"

    def active(title):
        return ui.x("getactivewindow", "getwindowname", search=True) == title

    with launch(log, project) as (app, first):
        edit(file.name, text)
        new_draft(peer)
        ui.drag(first, 77, 233, ui.WIDTH + 85, 270)
        second = ui.wait("detached chat", lambda: next((w for w in ui.windows() if w != first), None))
        ui.focus(second)
        copy_all(peer)
        ui.command("new workspace")
        ui.wait("other workspace", lambda: len(ui.windows()) == 1 and active("BloodOS · Window 3"))
        new_draft(hidden)
        path = checkpoint("window drafts", lambda tabs: all(draft(tabs, s) for s in (text, peer, hidden)))
        ui.command(file.name)
        ui.wait("original owner", lambda: len(ui.windows()) == 2 and active("BloodOS"))
        ui.key("ctrl+t")
        ui.wait("browser peer", lambda: len(snapshot(path)) == 4)
        ui.command("tile right")
        copy_all(text)
        ui.key("Home")
        ui.key("shift+Right")

        def layout():
            state = json.loads(path.read_text())
            editor = state["tabs"][0]
            if (state["window"] == 1 and len(state["windows"]) == 3 and
                    state["windows"][0]["secondary"] == 1 and editor["dirty"] and
                    (editor["anchor"], editor["caret"]) == (0, 1)):
                return state
        saved = ui.wait("tiled editor selection", layout)
        ui.evidence(first, "13-layout")
        crash(app)

    # launch() explicitly focuses the first mapped window, which would mask
    # a detached peer stealing keyboard input on startup.
    with ui.client(log, project) as app:
        ui.wait("restored visible workspace", lambda: len(ui.windows()) == 2)
        first = ui.x("search", "--onlyvisible", "--name", "^BloodOS$")
        ui.wait("foreground editor", lambda: active("BloodOS") and online(first))
        reset_clipboard()

        def selected():
            # Widget focus can arrive a frame after the window becomes active.
            if not active("BloodOS"):
                return False
            ui.key("ctrl+c")
            return sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3) == text[:1].encode()

        ui.wait("restored selection", selected)
        ui.evidence(first, "14-restored-layout")
        copy_all(text)
        ui.command("switch to workspace 2")
        ui.wait("hidden workspace", lambda: len(ui.windows()) == 1 and active("BloodOS · Window 3"))
        copy_all(hidden)
        # A fresh checkpoint proves the layout and handles survived in memory.
        ui.wait("checkpoint in other workspace", lambda: json.loads(path.read_text())["window"] == 3)
        restored = json.loads(path.read_text())
        assert restored["windows"] == saved["windows"]
        fields = ("id", "window", "app", "key", "started", "path", "dirty", "draft")
        for before, after in zip(saved["tabs"], restored["tabs"], strict=True):
            assert all(before[k] == after[k] for k in fields)

        ui.command("window 2")
        ui.wait("detached owner", lambda: len(ui.windows()) == 2 and active("BloodOS · Window 2"))
        copy_all(peer)
        ui.command("quit bloodos")
        ui.wait("foreground save prompt", lambda: active("BloodOS") and primary(first))
        ui.evidence(first, "15-quit")
        ui.key("Escape")
        ui.wait("cancel save prompt", lambda: not primary(first))
        copy_all(text)
        assert file.read_text() == "Original"
        crash(app)

    # Omission must not be interpreted as a deliberately empty editor draft.
    del saved["tabs"][0]["draft"]
    malformed = json.dumps(saved).encode()
    path.write_bytes(malformed)
    with launch(log, project) as (app, w):
        assert ui.screen(w).crop(APP_ROWS) == blank
        new_draft("Private fallback")
        time.sleep(2.2)  # A normal checkpoint would have replaced the damaged file by now.
        crash(app)
    assert path.read_bytes() == malformed

    # An empty deletion can look like a clean editor if its dirty flag is
    # lost. Even quitting the blank fallback must leave that evidence intact.
    editor = saved["tabs"][0]
    editor.update(draft="", anchor=0, caret=0)
    assert editor["dirty"] and editor["revision"]
    del editor["dirty"]
    deletion = json.dumps(saved).encode()
    path.write_bytes(deletion)
    with launch(log, project) as (app, w):
        assert ui.screen(w).crop(APP_ROWS) == blank
        close(app)
    assert path.read_bytes() == deletion and file.read_text() == "Original"


def quit_workspaces(log):
    project = ui.PROJECT.parent / "quit-workspaces"
    project.mkdir()
    sp.run(["git", "init", "-q"], cwd=project, check=True)
    first, second = project / "one/notes.txt", project / "two/notes.txt"
    for file in (first, second):
        file.parent.mkdir()
        file.write_text("Original")
    saved, remaining = "Save in workspace one", "Keep until discarded"

    def foreground(w):
        return ui.windows() == [w] and ui.x("getactivewindow") == w

    def copied_after_cancel():
        if ui.bounds(two)[2:] != (ui.WIDTH, ui.HEIGHT) or not foreground(two) or not online(two) or primary(two):
            return False
        # Editor focus may arrive a frame after the resized dialog is gone.
        ui.key("ctrl+a")
        ui.key("ctrl+c")
        return sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3) == remaining.encode()

    with launch(log, project) as (app, one):
        edit("one/notes.txt", saved)
        ui.command("new workspace")
        two = ui.wait("second workspace", lambda: next((w for w in ui.windows() if w != one), None))
        ui.wait("second workspace active", lambda: foreground(two))
        edit("two/notes.txt", remaining)
        ui.command("rename session")
        ui.key("ctrl+a")
        ui.type_text("Unrelated title")
        ui.key("Return")
        path = checkpoint("dirty editors in both workspaces", lambda tabs:
                          len(tabs) == 2 and draft(tabs, saved) and draft(tabs, remaining)
                          and tabs[1]["alias"] == "Unrelated title")
        before = snapshot(path)
        assert [(t["window"], t["path"]) for t in before] == [(1, "one/notes.txt"), (2, "two/notes.txt")]
        ui.command("quit bloodos")
        ui.wait("first workspace save prompt", lambda: foreground(one) and primary(one))
        ui.evidence(one, "16-first-save")
        ui.key("alt+F4")
        time.sleep(.4)
        assert foreground(one) and primary(one), "Window close moved the pending decision to another workspace"
        assert first.read_text() == second.read_text() == "Original"
        ui.x("mousemove", "--window", one, 825, 221, "click", 1)  # Save
        ui.wait("first workspace saved", lambda: first.read_text() == saved)
        ui.wait("second workspace save prompt", lambda: foreground(two) and primary(two))
        saved_time = first.stat().st_mtime_ns
        ui.evidence(two, "17-second-save")
        ui.x("windowsize", two, 420, 320)
        ui.wait("narrow prompt", lambda: ui.bounds(two)[2:] == (420, 320))
        time.sleep(.3)
        ui.evidence(two, "18-narrow-save")
        ui.key("Escape")
        ui.x("windowsize", two, ui.WIDTH, ui.HEIGHT)
        reset_clipboard()
        ui.wait("second draft retained after Cancel", copied_after_cancel)
        assert second.read_text() == "Original"
        ui.wait("only the second draft remains", lambda: [t["draft"] for t in snapshot(path)] == ["", remaining])

        ui.command("quit bloodos")
        ui.wait("second prompt again", lambda: foreground(two) and primary(two))
        blocker = path.with_suffix(".tmp")
        blocker.mkdir()
        previous = path.read_bytes()
        prompt = ui.screen(two).crop(DIALOG_TITLE)
        ui.x("mousemove", "--window", two, 746, 221, "click", 1)  # Discard
        ui.wait("blocked checkpoint after discard", lambda: primary(two) and ui.screen(two).crop(DIALOG_TITLE) != prompt)
        ui.evidence(two, "19-retry")
        assert path.read_bytes() == previous
        blocker.rmdir()
        ui.x("mousemove", "--window", two, 825, 221, "click", 1)  # Retry
        assert app.wait(timeout=5) == 0

    assert first.read_text() == saved and second.read_text() == "Original"
    assert first.stat().st_mtime_ns == saved_time, "Retry repeated the first save"
    assert json.loads(path.read_text())["window"] == 2
    clean, = snapshot(path)
    assert not clean["dirty"] and not clean["draft"]
    assert (clean["id"], clean["window"], clean["path"]) == (before[0]["id"], 1, "one/notes.txt")
    with ui.client(log, project) as app:
        two = ui.wait("restored second workspace", lambda: ui.x(
            "search", "--onlyvisible", "--name", "^BloodOS .*Window 2$", search=True))
        ui.wait("connected second workspace", lambda: foreground(two) and online(two))
        ui.command("switch to workspace 1")
        ui.wait("saved editor restored", lambda: json.loads(path.read_text())["window"] == 1)
        restored, = snapshot(path)
        assert all(restored[k] == clean[k] for k in ("id", "path", "window", "dirty", "draft", "alias"))
        copy_all(saved)
        ui.command("quit bloodos")
        assert app.wait(timeout=5) == 0


def delayed_save(log, action):
    project = ui.PROJECT.parent / f"save-{action}"
    project.mkdir()
    sp.run(["git", "init", "-q"], cwd=project, check=True)
    file = project / "notes.txt"
    file.write_text("Original")
    saved = f"Save before {action}"
    newer = saved + "x"
    held = Path.home() / "held-save"
    writes = Path.home() / "save-attempts"
    relay = ui.ROOT / "host/test/delayed_save.mjs"

    def save():
        if action == "quit":
            ui.command("quit bloodos")
        else:
            ui.key("ctrl+w")
        ui.wait(f"save before {action}", lambda: primary(w))
        ui.x("mousemove", "--window", w, 825, 221, "click", 1)

    def retained(text):
        # Quit can write a clean checkpoint immediately before exiting.
        assert app.poll() is None, "A stale save receipt quit BloodOS"
        tabs = snapshot(path)
        assert tabs and tabs[0]["id"] == original["id"] and tabs[0]["open"], "A stale save receipt closed the editor"
        return tabs[0]["dirty"] == bool(text) and tabs[0]["draft"] == text

    with patch.dict(os.environ, BLOODOS_CLIENT=str(relay)), launch(log, project) as (app, w):
        edit(file.name, saved)
        path = checkpoint("initial edit", lambda tabs: draft(tabs, saved))
        original, = snapshot(path)
        save()
        revision = ui.wait("held save receipt", lambda: held.exists() and held.read_text())
        assert file.read_text() == saved and revision != original["revision"]
        ui.wait("dismissed save prompt", lambda: not primary(w))
        ui.key("ctrl+End")
        ui.key("x")
        ui.wait("edit during save", lambda: draft(snapshot(path), newer))
        ui.key("ctrl+z")
        ui.wait("undo during save", lambda: draft(snapshot(path), saved))
        held.unlink()
        ui.wait("clean editor after acknowledgement", lambda: retained(""))

        ui.key("ctrl+shift+z")
        ui.wait("redo after save", lambda: retained(newer))
        copy_all(newer)
        assert snapshot(path)[0]["revision"] == revision and file.read_text() == saved
        assert writes.read_text() == "w"
        ui.evidence(w, f"20-redo-after-{action}")

        # A fresh decision with no intervening edit must still take effect.
        save()
        if action == "close":
            ui.wait("closed editor", lambda: not snapshot(path))
            close(app)
        else:
            assert app.wait(timeout=5) == 0
        assert file.read_text() == newer and writes.read_text() == "ww"
        writes.unlink()


def failed_quit(log, blank):
    project = ui.PROJECT.parent / "failed-quit"
    project.mkdir()
    sp.run(["git", "init", "-q"], cwd=project, check=True)
    file = project / "example.txt"
    file.write_text("Original")

    with launch(log, project) as (app, w):
        edit(file.name, "Discard on quit")
        path = checkpoint("only a dirty editor", lambda tabs:
                          len(tabs) == 1 and tabs[0]["dirty"] and draft(tabs, "Discard on quit"))
        # Block staging only after the store has opened and committed the edit.
        blocker = path.with_suffix(".tmp")
        blocker.mkdir()
        previous = path.read_bytes()
        ui.key("ctrl+shift+q")
        ui.wait("save prompt", lambda: primary(w))
        ui.x("mousemove", "--window", w, 746, 221, "click", 1)  # Discard
        time.sleep(.3)
        assert app.poll() is None, "Quit silently left a discarded edit in recovery"
        assert path.read_bytes() == previous
        ui.evidence(w, "10-failed-checkpoint")
        ui.key("Escape")
        ui.wait("cancel failed quit", lambda: not primary(w))
        ui.key("ctrl+shift+q")
        ui.wait("retry prompt", lambda: primary(w))
        blocker.rmdir()
        ui.x("mousemove", "--window", w, 825, 221, "click", 1)  # Retry
        assert app.wait(timeout=5) == 0
    assert file.read_text() == "Original" and snapshot(path) == []

    with launch(log, project) as (app, w):
        assert ui.evidence(w, "10-after-retry").crop(APP_ROWS) == blank, "Discarded editor reopened"
        ui.command("light theme")
        new_draft("Clear before quitting")
        ui.wait("chat checkpoint", lambda: draft(snapshot(path), "Clear before quitting"))
        blocker.mkdir()
        previous = path.read_bytes()
        ui.key("ctrl+a")
        ui.key("BackSpace")
        ui.key("ctrl+shift+q")
        ui.wait("failed quit after clearing the chat", lambda: primary(w))
        ui.evidence(w, "10-cleared-draft")
        # A resize normally schedules a checkpoint after 500 ms. Even if the
        # store recovers, only Retry should replace the file under this dialog.
        blocker.rmdir()
        ui.x("windowsize", w, 420, 320)
        ui.wait("narrow window", lambda: ui.bounds(w)[2:] == (420, 320))
        time.sleep(.8)
        assert path.read_bytes() == previous
        ui.evidence(w, "10-narrow-quit")
        ui.key("Tab")  # Cancel has focus by default. Tab selects Quit anyway.
        ui.key("Return")
        assert app.wait(timeout=5) == 0
    assert path.read_bytes() == previous, "Quit anyway replaced the last good checkpoint"


@contextmanager
def blocked_quit(app, w, path, external, text, name):
    def failed_autosave():
        assert path.read_bytes() == external, "Autosave replaced an external checkpoint edit"
        # Amber recovery warning directly above the green connection dot.
        red, green, blue = ui.screen(w).getpixel((27, 728))
        return red > blue + 64 and green > blue + 32

    new_draft(text)
    ui.wait("autosave conflict", failed_autosave)
    ui.key("ctrl+shift+q")
    ui.wait("quit blocked by external change", lambda: primary(w))
    ui.evidence(w, name)
    ui.key("Escape")
    ui.wait("cancel blocked quit", lambda: not primary(w))
    copy_all(text)
    ui.key("ctrl+shift+q")
    ui.wait("retry after external change", lambda: primary(w))
    assert path.read_bytes() == external
    yield  # Restore the original checkpoint before choosing Retry.
    ui.x("mousemove", "--window", w, 825, 221, "click", 1)  # Retry
    assert app.wait(timeout=5) == 0
    assert draft(snapshot(path), text)


def replaced_checkpoint(log, project, path, foreign):
    scope = json.loads(path.read_bytes())["scope"]
    assert scope != json.loads(foreign)["scope"]
    original = path.with_suffix(".original")
    incoming = path.with_suffix(".incoming")
    incoming.touch(mode=0o600)
    incoming.write_bytes(foreign)
    with launch(log, project) as (app, w):
        # Simulate a backup restore while the client holds the workspace lock.
        path.rename(original)
        incoming.replace(path)
        with blocked_quit(app, w, path, foreign, "Keep this local draft", "11-replaced-checkpoint"):
            path.rename(incoming)
            original.replace(path)
    assert json.loads(path.read_bytes())["scope"] == scope
    assert incoming.read_bytes() == foreign


def edited_checkpoint(log, project, path):
    with launch(log, project) as (app, w):
        original = path.read_bytes()
        prior = path.stat()

        def overwrite(data):
            path.write_bytes(data)
            os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
            current = path.stat()
            assert os.path.samestat(prior, current) and current.st_size == prior.st_size
            assert current.st_mtime_ns == prior.st_mtime_ns

        # Substitute a valid draft without changing file identity, size or mtime.
        external = original.replace(b"Other checkout", b"External draft")
        assert draft(json.loads(external)["tabs"], "External draft")
        overwrite(external)
        with blocked_quit(app, w, path, external, "Keep my newer draft", "11-edited-checkpoint"):
            overwrite(original)
    assert draft(snapshot(path), "Other checkout")


def moved_store(log, project, path, foreign):
    original = STORE.with_name("original")
    replacement = STORE.with_name("replacement")
    text = "Keep this draft after moving the store"
    with launch(log, project) as (app, w):
        STORE.rename(original)
        previous = (original / path.name).read_bytes()
        STORE.mkdir(mode=0o700)
        path.touch(mode=0o600)
        path.write_bytes(foreign)
        with blocked_quit(app, w, path, foreign, text, "11-moved-store"):
            assert (original / path.name).read_bytes() == previous, "Saved into a detached directory"
            STORE.rename(replacement)
            original.rename(STORE)
    with launch(log, project) as (app, w):
        copy_all(text)
        close(app)
    assert (replacement / path.name).read_bytes() == foreign


def other_checkout(log, path, blank):
    project = ui.PROJECT.parent / "other" / ui.PROJECT.name
    project.mkdir(parents=True)
    sp.run(["git", "init", "-q"], cwd=project, check=True)
    original = path.read_bytes()
    first, second = project / "first.txt", project / "second.txt"
    first.write_text("First")
    second.write_text("Second")
    with launch(log, project) as (app, w):
        assert ui.evidence(w, "10-other-checkout").crop(APP_ROWS) == blank
        new_draft("Other checkout")
        other = checkpoint("separate checkout state", lambda tabs: draft(tabs, "Other checkout"))
        assert other != path and len(snapshot(other)) == 1
        edit(first.name, "Save this edit")
        edit(second.name, "Discard this edit")
        ui.key("ctrl+shift+q")
        time.sleep(.3)
        ui.x("mousemove", "--window", w, 825, 221, "click", 1)  # Save
        ui.wait("first file saved", lambda: first.read_text() == "Save this edit")
        time.sleep(.3)
        ui.evidence(w, "11-confirm-second")
        ui.x("mousemove", "--window", w, 746, 221, "click", 1)  # Discard
        assert app.wait(timeout=5) == 0
        assert second.read_text() == "Second"
    replaced_checkpoint(log, project, other, original)
    edited_checkpoint(log, project, other)
    moved_store(log, project, other, original)
    other.write_text('{"version":')
    with launch(log, project) as (app, w):
        new_draft("Recovered from broken state")
        # With persistence blocked, an ordinary quit must offer a way back.
        ui.key("ctrl+shift+q")
        time.sleep(.3)
        ui.evidence(w, "12-corrupt-state")
        ui.key("Escape")
        time.sleep(.3)
        copy_all("Recovered from broken state")
        ui.key("ctrl+shift+q")
        time.sleep(.3)
        ui.x("mousemove", "--window", w, 780, 221, "click", 1)  # Discard and quit
        assert app.wait(timeout=5) == 0
    assert other.read_text() == '{"version":' and path.read_bytes() == original


if __name__ == "__main__":
    with ui.workspace(Preview) as (log, port):
        path, blank = clean_restart(log)
        populate_and_kill(log, port, path)
        check_private_launch(log, path, blank)
        restore(log, path)
        window_crash(log, blank)
        quit_workspaces(log)
        delayed_save(log, "close")
        delayed_save(log, "quit")
        failed_quit(log, blank)
        other_checkout(log, path, blank)
    print("PASS clean restart, multi-window crash, isolation, read-only, reconnect, conflicts, workspace quit, failed quit, live shell and no replay")

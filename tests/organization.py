"""Private X11 regression for session labels, ordering and window ownership."""
from contextlib import chdir
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import recovery


def settle():
    time.sleep(.24)


def submit(value):
    ui.key("ctrl+a")
    ui.type_text(value)
    ui.key("Return")
    settle()


def rename(name, workspace=False):
    ui.command("rename workspace" if workspace else "rename session")
    submit(name)


def switch(value):
    ui.key("ctrl+shift+k")
    settle()
    ui.type_text(value)
    ui.key("Return")
    settle()


def owner(w):
    return ui.x("getactivewindow") == w


def state():
    path = next(recovery.STORE.glob("*.json"), None)
    if path:
        return json.loads(path.read_text())
    return {"tabs": [], "windows": []}


def order(*names):
    ui.wait(f"order {names}", lambda: tuple(t["alias"] for t in state()["tabs"]) == names)


def name_draft(name):
    recovery.new_draft(f"{name} contents")
    rename(name)


def quit_all(app):
    ui.command("quit bloodos")
    assert app.wait(timeout=5) == 0


def terminal_switch(w):
    ui.key("ctrl+shift+t")
    shell = ui.wait("terminal", lambda: next((t for t in state()["tabs"] if t["app"] == "terminal"), None))
    settle()
    # Bash binds Ctrl+B to backward-char. Both toggles must leave the
    # command and caret intact, with input focus still in the terminal.
    ui.type_text("touch pre")
    for visible in (False, True):
        ui.key("ctrl+shift+b")
        ui.wait(f"terminal sidebar visible={visible}", lambda: any(
            win["active"] == shell["id"] and win["sidebar"] == visible for win in state()["windows"]))
    ui.type_text("served")
    # Ctrl+Shift+K must not trigger Bash's kill-line at the start of the command.
    ui.key("Home")
    switch("Delta")
    recovery.copy_all("Delta contents")
    switch(f"Terminal {shell['id']}")
    ui.evidence(w, "12-terminal-return")
    ui.key("Return")
    ui.wait("unchanged command line", (ui.PROJECT / "preserved").exists)
    ui.type_text("touch erased")
    ui.key("Home")
    ui.key("ctrl+k")
    ui.type_text("touch second")
    ui.key("Return")
    ui.wait("native kill-line", (ui.PROJECT / "second").exists)
    assert not (ui.PROJECT / "erased").exists()


def organize(log):
    with recovery.launch(log) as (app, first):
        rename("Studio", True)
        name_draft("Alpha")
        name_draft("Beta")
        name_draft("Gamma")
        order("Alpha", "Beta", "Gamma")
        ui.evidence(first, "01-names")
        ui.key(72)  # F6
        settle()
        ui.key("Up")
        settle()
        ui.evidence(first, "02-row-focus")
        ui.key(68)  # F2
        settle()
        ui.evidence(first, "03-rename")
        submit("Planning")
        order("Alpha", "Planning", "Gamma")
        recovery.copy_all("Gamma contents")
        ui.key(72)
        settle()
        ui.key("ctrl+shift+Up")
        settle()
        ui.evidence(first, "04-key-order")
        order("Alpha", "Gamma", "Planning")
        ui.x("keydown", "Shift_L", "key", 76, "keyup", "Shift_L")
        settle()
        ui.evidence(first, "05-row-menu")
        ui.key("Escape")
        settle()
        ui.key(72)
        settle()
        ui.key("Down")
        settle()
        ui.evidence(first, "05-arrow")
        ui.key("Return")
        settle()
        recovery.copy_all("Beta contents")
        ui.drag(first, 77, 233, 77, 308)
        ui.evidence(first, "06-drag-order")
        order("Gamma", "Planning", "Alpha")
        ui.command("tile right")
        ui.wait("tile", lambda: state()["windows"][0]["secondary"] == 3)
        ui.drag(first, 76, 299, ui.WIDTH + 85, 270)
        second = ui.wait("tear off", lambda: next((w for w in ui.windows() if w != first), None))
        ui.focus(second)
        recovery.copy_all("Alpha contents")
        switch("Planning")
        ui.wait("visit first owner", lambda: owner(first))
        recovery.copy_all("Beta contents")
        ui.command("Alpha")
        ui.wait("visit second owner", lambda: owner(second))
        recovery.copy_all("Alpha contents")
        ui.command("new workspace")
        other = ui.wait("second workspace", lambda: next((w for w in ui.windows() if w not in [first, second]), None))
        ui.focus(other)
        rename("Review", True)
        name_draft("Delta")
        ui.key("ctrl+shift+k")
        settle()
        ui.type_text("Studio")
        settle()
        ui.evidence(other, "07-cross-workspace")
        submit("Planning")
        ui.wait("hidden owner activated", lambda: owner(first) and set(ui.windows()) == {first, second})
        recovery.copy_all("Beta contents")
        ui.evidence(first, "08-tile")
        switch("Alpha")
        ui.wait("visit detached", lambda: owner(second))
        ui.key("ctrl+q")
        ui.wait("return detached to owner", lambda: ui.windows() == [first])
        settle()
        recovery.copy_all("Alpha contents")
        ui.key("ctrl+shift+q")
        ui.wait("close workspace switches to peer", lambda: ui.windows() == [other] and owner(other))
        recovery.copy_all("Delta contents")
        switch("Alpha")
        ui.wait("select original workspace", lambda: owner(first))
        quit_all(app)
        saved = state()
        assert saved["workspace_names"] == [{"id": 1, "name": "Studio"}, {"id": 2, "name": "Review"}]
        assert saved["windows"][0]["primary"] == 2 and saved["windows"][0]["secondary"] == 3
        assert [t["window"] for t in saved["tabs"]] == [1, 1, 1, 3]


def restore(log):
    # A relative checkout must reach the same host and checkpoint as the
    # absolute path in the first launch, even with an inherited PWD.
    with chdir(ui.PROJECT), recovery.launch(log, Path(".")) as (app, w):
        ui.evidence(w, "09-restart")
        recovery.copy_all("Alpha contents")
        order("Gamma", "Planning", "Alpha", "Delta")
        switch("Delta")
        other = ui.wait("restored named workspace", lambda: next((id for id in ui.windows() if id != w), None))
        ui.wait("restored owner", lambda: owner(other))
        recovery.copy_all("Delta contents")
        ui.command("light theme")
        for _ in range(24):
            ui.key("ctrl+n")
            time.sleep(.075)
        settle()
        rename("End of list")
        ui.key(72)
        settle()
        ui.evidence(other, "10-scroll-focus")
        ui.key("Up")
        settle()
        ui.key("Return")
        settle()
        ui.type_text("Near the end")
        recovery.copy_all("Near the end")
        ui.key("ctrl+Tab")
        settle()
        ui.type_text("Last draft")
        recovery.copy_all("Last draft")
        ui.wait("last tab selected", lambda: state()["tabs"][-1].get("draft") == "Last draft")
        ui.key("ctrl+Tab")
        settle()
        recovery.copy_all("Delta contents")
        ui.evidence(other, "11-wrapped")
        terminal_switch(other)
        quit_all(app)


if __name__ == "__main__":
    with ui.workspace() as (log, _):
        organize(log)
        restore(log)
    print("PASS rename, reorder, keyboard navigation, peer activation, window close and restart")

"""Quick Open, literal project search and draft navigation on the private X11 server."""
from pathlib import Path
import subprocess as sp
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui


def find(w, text, step):
    ui.key("ctrl+shift+f")
    time.sleep(.2)
    ui.type_text(text)
    time.sleep(.65)
    ui.evidence(w, step)
    ui.key("Return")
    time.sleep(.45)


def selected(expected):
    ui.key("ctrl+c")
    time.sleep(.25)
    actual = sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3)
    assert actual == expected, actual


def scenario(pid, start, port):
    w = ui.wait("BloodOS window", lambda: next(iter(ui.windows()), None))
    ui.focus(w)
    ui.wait("workspace", lambda: any(ui.STATE.glob("workspaces/*/userdata/secrets/bloodos-operator.json")))
    time.sleep(.6)
    path = ui.PROJECT / "sample.txt"
    original = "first line\n" * 75 + "💡 A.Token here\nlast\n"
    path.write_text(original)
    (ui.PROJECT / "another.txt").write_text("axtoken\n")
    (ui.PROJECT / ".env").write_text("A.Token private\n")
    (ui.PROJECT / ".gitignore").write_text("omitted\n")
    (ui.PROJECT / "omitted").write_text("A.Token ignored\n")

    find(w, "a.token", "01-project-hits")
    selected(b"A.Token")
    ui.evidence(w, "02-jump")
    ui.key("ctrl+Home")
    ui.type_text("draft")
    ui.key("Return")
    # Reject a stale full query, then narrow from the file picker.
    ui.key("ctrl+o")
    time.sleep(.2)
    ui.type_text("not-a-filename")
    time.sleep(.35)
    ui.key("Return")
    ui.key("ctrl+a")
    ui.type_text("another")
    time.sleep(.45)
    ui.evidence(w, "03-quick-open")
    ui.key("Return")
    time.sleep(.4)
    ui.check_clipboard(b"axtoken\n")

    ui.x("windowsize", w, 440, 460)
    ui.wait("narrow window", lambda: ui.bounds(w)[2:] == (440, 460))
    find(w, "a.token", "04-narrowed")
    selected(b"A.Token")
    ui.check_clipboard(("draft\n" + original).encode())
    assert path.read_text() == original
    ui.evidence(w, "05-draft")
    ui.key("ctrl+f")
    time.sleep(.2)
    ui.type_text("draft")
    time.sleep(.25)
    ui.evidence(w, "06-local-find")
    ui.key("Escape")
    time.sleep(.25)
    selected(b"draft")
    print("ok   project search jumped to a literal UTF-8 match and preserved the live draft")


if __name__ == "__main__":
    ui.main(scenario)

"""Quick Open, literal project search and draft navigation on the private X11 server."""
from pathlib import Path
import subprocess as sp
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui


def ready(w):
    # The green dot appears before "Refreshing… · Local" shortens to "Local".
    image = ui.screen(w)
    red, green, blue = image.getpixel((27, 756))
    return green > max(red, blue) + 32 and image.crop((90, 745, 180, 768)).getextrema()[0][1] < 32


def picker(w, chord):
    ui.key(chord)
    # Wait for the top edge of the query field's focus ring at either size.
    _, _, width, height = ui.bounds(w)
    x, y = width // 2, round(height * .16) + 6
    ui.wait("focused search field", lambda: ui.screen(w).crop((x, y - 1, x + 1, y + 2)).getextrema()[0][1] > 80)


def find(w, text, step):
    picker(w, "ctrl+shift+f")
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
    ui.wait("connected local workspace", lambda: ready(w))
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
    picker(w, "ctrl+o")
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

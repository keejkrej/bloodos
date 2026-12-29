"""Human side of the offline agent control smoke. Reuse the private X11 harness."""
from pathlib import Path
import subprocess as sp
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import desktop as ui


class Importer(ui.Preview):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<!doctype html><title>Importer</title>
            <style>body{background:#275985;color:white;font:18px sans-serif;padding:2em}
            textarea,button{display:block;font:16px monospace;margin:10px 0;padding:10px}</style>
            <h1>Import preview</h1><label>CSV<textarea rows=4></textarea></label>
            <button onclick="document.querySelector('p').textContent =
              document.querySelector('textarea').value.trim().split(/\\n/).length + ' rows ready'">Preview</button>
            <p>Waiting for input</p>""")


def stage(name):
    def ready():
        if (Path.home() / "failure").exists():
            raise AssertionError((Path.home() / "failure").read_text())
        return (Path.home() / name).exists()
    ui.wait(name, ready, timeout=16)
    time.sleep(.45)


def scenario(pid, start, port):
    w = ui.wait("BloodOS window", lambda: next(iter(ui.windows()), None))
    ui.focus(w)
    ui.wait("isolated server", lambda: any(ui.STATE.glob("workspaces/*/userdata/server-runtime.json")))
    (Path.home() / "url").write_text(f"http://127.0.0.1:{port}/")
    fixture = "name,score\nAlice,10\nBob,20\n"
    ui.SOURCE.write_text(fixture)
    time.sleep(.65)
    ui.command("open file")
    ui.type_text("greeting")
    time.sleep(.45)
    ui.key("Return")
    time.sleep(.45)
    ui.key("ctrl+n")
    time.sleep(.3)
    ui.type_text("Find Bob and check the import preview")
    ui.key("Return")

    def click(x, y):
        ui.x("mousemove", "--window", w, x, y, "sleep", ".12", "mousedown", 1, "sleep", ".12", "mouseup", 1)

    stage("find-request")
    ui.evidence(w, "01-allow-find")
    click(813, 312)
    stage("browser-request")
    ui.evidence(w, "02-allow-browser")
    click(795, 340)
    stage("opened")
    ui.type_text("Draft ")
    (Path.home() / "draft").touch()
    stage("preview")
    assert ui.SOURCE.read_text() == fixture
    assert ui.x("getactivewindow") == w
    ui.type_text("preserved")
    time.sleep(.25)
    ui.evidence(w, "03-background-preview")
    ui.key("ctrl+a")
    ui.key("ctrl+c")
    time.sleep(.15)
    draft = sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3)
    assert draft == b"Draft preserved", "The background action interrupted the active composer"
    ui.command("greeting")
    time.sleep(.45)
    ui.evidence(w, "04-find")
    ui.command("Importer")
    ui.wait("rendered background tab", lambda: ui.screen(w).getpixel((850, 600)) == (39, 89, 133))
    ui.evidence(w, "05-import-ready")
    click(1154, 68)
    time.sleep(.4)
    (Path.home() / "revoked").touch()
    stage("denied")
    ui.wait("provider completion", lambda: "The stand-in ran its command (one two)." in
            (Path.home() / "stand-in.log").read_text())
    ui.evidence(w, "06-revoked")
    print("PASS native Find line 3, background Browser, 2 rows ready, revoked access denied")


if __name__ == "__main__":
    ui.main(scenario, Importer)

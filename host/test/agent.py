"""Human side of the offline agent control smoke. Reuse the private X11 harness."""
from pathlib import Path
import subprocess as sp
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import desktop as ui


class Importer(ui.Preview):
    def log_message(self, *_):
        pass  # Keep private tab paths out of test logs.

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        if self.path == "/draft":
            self.wfile.write(b"""<!doctype html><title>Personal draft</title>
                <style>body{background:#285443;color:white;font:18px sans-serif;padding:2em}
                input,button{font:18px sans-serif;padding:12px}</style>
                <h1>Personal draft</h1><input autofocus placeholder="Test value">
                <script>let checks = 0</script>
                <button onclick="document.querySelector('p').textContent =
                    document.querySelector('input').value === 'Keep me' ? 'Draft verified ' + ++checks : 'Missing draft'">
                    Check</button><p>Waiting</p>""")
            return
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
    ui.key("ctrl+t")
    time.sleep(.4)
    ui.type_text(f"http://127.0.0.1:{port}/draft")
    ui.key("Return")
    ui.wait("user tab", lambda: ui.screen(w).getpixel((850, 600)) == (40, 84, 67))
    ui.x("mousemove", "--window", w, 355, 266, "click", 1)
    ui.type_text("Keep me")
    time.sleep(.2)
    ui.evidence(w, "00-user-tab")
    ui.drag(w, 80, 329, ui.WIDTH + 85, 270)
    peer = ui.wait("user tab detached", lambda: next((win for win in ui.windows() if win != w), None))
    ui.focus(w)
    ui.command("open file")
    ui.type_text("greeting.txt")
    time.sleep(.45)
    ui.key("Return")
    time.sleep(.45)
    ui.key("ctrl+n")
    time.sleep(.3)
    ui.type_text("Find Bob and check the import preview")
    ui.key("Return")

    def click(x, y, window=w):
        ui.x("mousemove", "--window", window, x, y, "sleep", ".12", "mousedown", 1, "sleep", ".12", "mouseup", 1)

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
    ui.evidence(w, "06-revoked")
    ui.command("Find Bob")
    (Path.home() / "handoff").touch()
    stage("request-selection")
    ui.evidence(w, "07-private-picker")
    ui.key("Escape")
    stage("selection-denied")
    (Path.home() / "retry").touch()
    stage("request-again")
    click(472, 268)
    time.sleep(.4)
    ui.evidence(w, "08-confirm-selection")
    click(805, 362)
    stage("verified")
    assert ui.x("getactivewindow") == w, "The agent switched windows"
    click(94, 727)  # Sidebar access indicator.
    time.sleep(.35)
    ui.evidence(w, "09-agent-access")
    click(522, 380)
    (Path.home() / "paused").touch()
    stage("pause-confirmed")
    ui.evidence(w, "10-paused")
    click(522, 380)
    time.sleep(.45)
    (Path.home() / "resumed").touch()
    stage("resume-confirmed")
    click(380, 380)
    ui.wait("original browser window", lambda: ui.x("getactivewindow") == peer)
    ui.wait("original document", lambda: ui.screen(peer).getpixel((850, 600)) == (40, 84, 67))
    ui.evidence(peer, "11-user-draft")
    ui.command("Agent access")
    click(450, 380, peer)
    ui.wait("requesting chat window", lambda: ui.x("getactivewindow") == w)
    ui.focus(peer)
    ui.x("key", "alt+F4")
    ui.wait("detached window closed", lambda: ui.windows() == [w])
    ui.wait("shared draft returned", lambda: ui.screen(w).getpixel((850, 600)) == (40, 84, 67))
    (Path.home() / "returned").touch()
    stage("return-verified")
    ui.evidence(w, "12-returned-draft")
    ui.command("Agent access")
    click(603, 380)
    (Path.home() / "end-handoff").touch()
    stage("handoff-ended")
    ui.wait("provider completion", lambda: "The stand-in ran its command (one two)." in
            (Path.home() / "stand-in.log").read_text())
    ui.evidence(w, "13-access-ended")
    print("PASS existing tab, denial, retained user form, pause/resume, switch, return with grant, revoke")
    print("PASS native Find line 3, background Browser, 2 rows ready, revoked access denied")


if __name__ == "__main__":
    ui.main(scenario, Importer)

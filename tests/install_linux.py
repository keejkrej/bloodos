"""Exercise the local Linux installer, menu and CLI only in a private test home."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess as sp
import sys
import time

app_id = "io.github.keejkrej.BloodOS"
lab = Path(sys.argv[1])
if not lab.name.startswith("bloodos-install-test.") or lab / "home" != Path.home():
    raise SystemExit("Use scripts/test-installation.")
home = lab / "Home %f $ ' \" ;"
data = lab / "desktop data %k & ☕"
project = lab / "workspace ☃ $HOME ; $(touch unwanted) ' \" %u ="
other = lab / "second checkout"
relative = lab / "actual working directory"
for path in [home, project, other, relative]:
    path.mkdir(mode=0o700)
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(data), XDG_STATE_HOME=str(lab / "state"),
                  XDG_CONFIG_HOME=str(lab / "config"), XDG_CACHE_HOME=str(lab / "cache"),
                  BLOODOS_HOME=str(lab / "service"), UNRELATED_TOKEN="never-store-me")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop as ui
import recovery

previous = Path(sys.argv[3])
app = data / app_id
command = home / ".local/bin/bloodos"
entry = data / f"applications/{app_id}.desktop"
icon = data / f"icons/hicolor/scalable/apps/{app_id}.svg"
paths = [command, entry, icon]
installer, uninstaller = Path("scripts/install-linux"), Path("scripts/uninstall-linux")


def run(*args, reject=None, **options):
    proc = sp.run(args, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=40, **options)
    if reject:
        assert proc.returncode and reject in proc.stdout, (args, proc.stdout)
    else:
        assert proc.returncode == 0, (args, proc.stdout)
    return proc.stdout


def runtime(workspace):
    key = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    return lab / "service/workspaces" / key / "userdata/server-runtime.json"


def stop_installed(executable, *, service=False):
    # Compare against an open file, even if a failed assertion followed an
    # exchange/uninstall, or a startup failure left no runtime record to read.
    identity = os.fstat(executable.fileno())
    for path in Path("/proc").glob("[0-9]*/exe"):
        try:
            if not os.path.samestat(identity, path.stat()):
                continue
            fd = os.pidfd_open(int(path.parent.name))
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        try:
            if not os.path.samestat(identity, path.stat()):
                continue
            if service:
                args = (path.parent / "cmdline").read_bytes().split(b"\0")
                bases = {os.fsencode(runtime(p).parent.parent) for p in (project, other, relative)}
                private = any(k == b"--base-dir" and v in bases for k, v in zip(args, args[1:]))
                if args[1:2] != [b"serve"] or not private:
                    continue
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            assert select.select([fd], [], [], 5)[0], "Private process did not stop"
        except (FileNotFoundError, ProcessLookupError):
            pass
        finally:
            os.close(fd)


@contextmanager
def installed(workspace, *, menu=False, cwd=None, default=False):
    # The graphical environment lacks our private Node bin. The launcher
    # should find the Node selected at installation without copying the PATH.
    env = dict(os.environ, PATH="/usr/bin:/bin")
    argument = workspace if cwd is None else "."
    if cwd is not None:
        env["PWD"] = str(project)  # Deliberately stale and equal to the saved default.
    client = None
    with (app / "bloodos").open("rb") as desktop, (app / "bloodcode").open("rb") as server:
        try:
            if menu:
                sp.run(["gtk-launch", app_id], cwd=lab, env=env, check=True, timeout=10)
            else:
                args = [] if default else ["--workspace", argument]
                client = sp.Popen([command, *args], cwd=cwd or lab, env=env)
            w = ui.wait("installed desktop", lambda: next(iter(ui.windows()), None), timeout=20)
            ui.focus(w)
            ui.wait("connected workspace", lambda: recovery.online(w), timeout=20)
            proc = Path("/proc") / ui.x("getwindowpid", w)
            assert (proc / "exe").resolve() == app / "bloodos"
            assert (proc / "cmdline").read_bytes().split(b"\0")[1:] == [b"--workspace", os.fsencode(argument), b""]
            host = json.loads(runtime(workspace).read_text())["pid"]
            assert Path(f"/proc/{host}/exe").resolve() == app / "bloodcode"
            assert not (lab / "unwanted").exists()
            yield w
        except Exception:
            ui.screenshot_on_error()
            raise
        finally:
            try:
                stop_installed(desktop)
                if client:
                    client.wait(timeout=5)
            finally:
                stop_installed(server, service=True)
            ui.wait("installed desktop exit", lambda: not ui.windows())


def checkpoint(workspace):
    for path in (lab / "state/bloodos/device").glob("*.json"):
        state = json.loads(path.read_text())
        if state["scope"] == f"local:{workspace}":
            return path, state


note = project / "notes.txt"
editor = "Unsaved editor text"
message = "Unsent project prompt"
peer = "Unsent second prompt"


def tiled():
    result = checkpoint(project)
    if not result:
        return
    path, state = result
    tabs = state["tabs"]
    if len(tabs) == 2 and state["windows"][0]["secondary"]:
        file, chat = tabs
        window, = state["windows"]
        assert file["path"] == note.name and file["dirty"] and file["draft"] == editor
        assert chat["app"] == "chat" and not chat["started"] and chat["draft"] == message
        assert (window["primary"], window["secondary"]) == (chat["id"], file["id"])
        return path, state


def restored(text):
    recovery.reset_clipboard()

    def copied():
        ui.key("ctrl+a")
        ui.key("ctrl+c")
        time.sleep(.15)
        return sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3) == text.encode()
    ui.wait("restored draft focus", copied)


def verify_project(label, original, *, default):
    prior = tiled()[1]["tabs"][0]["caret"]
    with installed(project, default=default) as w:
        restored(editor)
        ui.evidence(w, label)
        ui.key("ctrl+shift+k")
        time.sleep(.25)
        ui.type_text("New chat")
        ui.key("Return")
        restored(message)
        ui.command(note.name)
        restored(editor)
        # Force the desktop to write a new checkpoint. The old bytes alone
        # cannot establish that the launcher actually restored both drafts.
        ui.key("Home" if prior else "End")

        def rewritten():
            result = tiled()
            if (result and result[1]["tabs"][0]["caret"] == (0 if prior else len(editor))
                    and result[1]["windows"] == original["windows"]):
                return result[1]
        state = ui.wait("restored editor and chat", rewritten)
        for before, after in zip(original["tabs"], state["tabs"], strict=True):
            for field in ("id", "app", "window", "key", "dirty", "draft", "revision"):
                assert before[field] == after[field]
        assert note.read_text() == "Original"


def fail_before_rename():
    # Simulate a filesystem without renameat2 support. The installer must
    # roll back new links or leave a previous installation unchanged.
    code = """
import runpy, sys
del sys.argv[0]
main = runpy.run_path(sys.argv[0])["main"]
def refuse(*args):
    raise OSError("exchange unavailable")
main.__globals__["publish"] = refuse
main()
"""
    run(sys.executable, "-I", "-c", code, installer, "--workspace", other, reject="exchange unavailable")


def late_launcher_change(case, reject):
    # Replace the menu entry at the first operation that would remove it,
    # after any public-path checks. A second writer can also race restoration.
    code = """
import os, runpy, sys
from pathlib import Path
del sys.argv[0]
entry = Path(sys.argv.pop(1))
case = sys.argv.pop(1)
main = runpy.run_path(sys.argv[0])["main"]
def refuse(*args):
    raise OSError("exchange unavailable")
if case == "rollback":
    main.__globals__["publish"] = refuse
def race(operation):
    def wrapped(path, *args, **kwargs):
        if path != entry:
            return operation(path, *args, **kwargs)
        assert entry.is_symlink()
        incoming = entry.with_suffix(".incoming")
        if case == "symlink":
            os.symlink(os.readlink(entry) + "/.", incoming)
        else:
            incoming.write_text("keep")
        incoming.replace(entry)
        result = operation(path, *args, **kwargs)
        if case == "collision":
            entry.write_text("newer")
        return result
    return wrapped
Path.rename = race(Path.rename)
Path.unlink = race(Path.unlink)
main()
"""
    rollback = case == "rollback"
    args = ["--workspace", other] if rollback else ["--uninstall"]
    output = run(sys.executable, "-I", "-c", code, installer, entry, case, *args, reject=reject)
    if case == "collision":
        held, = entry.parent.glob(f".bloodos-link-*/{entry.name}")
        assert held.read_text() == "keep" and str(held) in output
        assert entry.read_text() == "newer"
    elif case == "symlink":
        assert os.readlink(entry) == str(app / "bloodos.desktop") + "/."
    else:
        assert entry.read_text() == "keep"
        assert not any(entry.parent.glob(".bloodos-link-*"))
    entry.unlink()
    if rollback:
        assert not app.exists() and not any(os.path.lexists(path) for path in paths)
    else:
        assert os.readlink(command) == str(app / "command")
        assert os.readlink(icon) == str(app / "bloodos.svg")
        assert command.exists() and icon.exists()
        entry.symlink_to(app / "bloodos.desktop")


def late_change(when):
    # A writer can race the slow local verification or the rename itself.
    code = """
import runpy, sys
from pathlib import Path
del sys.argv[0]
target = Path(sys.argv.pop(1))
when = sys.argv.pop(1)
main = runpy.run_path(sys.argv[0])["main"]
original = main.__globals__[when]
def change(*args):
    result = original(*args)
    directory = target if when == "prepare" else args[0]
    (directory / "late-file").write_text("keep")
    return result
main.__globals__[when] = change
main()
"""
    run(sys.executable, "-I", "-c", code, installer, app, when, "--workspace", other,
        reject="modified files" if when == "prepare" else "Preserved at")


for workspace in [project, other, relative]:
    run("git", "-C", workspace, "init", "-q")
command.parent.mkdir(parents=True)
command.write_text("other command")
run(installer, "--workspace", project, reject="Refusing to overwrite")
assert command.read_text() == "other command" and not app.exists()
command.unlink()
command.symlink_to(lab / "absent")
run(installer, "--workspace", project, reject="Refusing to overwrite")
command.unlink()
app.mkdir()
run(installer, "--workspace", project, reject="Refusing")
app.rmdir()
print("ok    preserved existing command, dangling link and foreign app directory")

fail_before_rename()
assert not app.exists() and not any(os.path.lexists(path) for path in paths)
late_launcher_change("rollback", "exchange unavailable")
relocated = lab / "local release %u & ☕.tar.gz"
shutil.copyfile("out/dist/bloodos-linux-x86_64.tar.gz", relocated)
run(installer, "--archive", relocated, "--workspace", project)
relocated.unlink()
assert all(path.is_symlink() for path in paths)
assert app.stat().st_mode & 0o077 == 0
assert set(json.loads((app / "install.json").read_text())) == {"workspace", "node"}
assert str(project) not in entry.read_text()
run("desktop-file-validate", entry)
run(sys.executable, "-I", "-c",
    'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk; '
    'assert Gtk.IconTheme.get_default().load_icon("io.github.keejkrej.BloodOS", 64, 0).get_width() == 64')
for args in (["--workspace"], ["--workspace", ""], ["--workspace", "--fresh"],
             ["--workspace", project, "--workspace", other], ["--headless-render"]):
    run(command, *args, reject="Supply one value")
for arg in ("--workspace=" + str(other), "--workspce", "--unknown"):
    run(command, arg, reject="Unknown argument")
run(command, "--workspace", ".", cwd=relative, env=dict(os.environ, BLOODOS_SSH="localhost"),
    reject="BLOODOS_SSH requires --workspace /absolute/path/on/remote")
assert not runtime(project).exists()
project.rename(lab / "temporarily unavailable")
run(command, reject="saved workspace is unavailable")
(lab / "temporarily unavailable").rename(project)
run(command, "--doctor", env=dict(os.environ, PATH="/usr/bin:/bin"))


def upgrades():
    older = previous / installer
    if previous != Path.cwd():
        run(older, "--workspace", project)
    assert (app / "bloodos").read_bytes() == (previous / "out/bloodos").read_bytes()
    note.write_text("Original")
    with installed(project, default=True) as w:
        recovery.edit(note.name, editor)
        recovery.new_draft(message)
        ui.command("tile right")
        path, saved = ui.wait("both unsaved drafts in split", tiled)
        ui.evidence(w, "01-saved")
        initial = path.read_bytes()
        before = app.stat().st_ino
        for args in [(installer, "--workspace", other), (uninstaller,)]:
            run(*args, reject="Quit BloodOS")
            assert before == app.stat().st_ino and all(item.exists() for item in paths)
            assert path.read_bytes() == initial
            assert not (lab / "unwanted").exists()
    # The client stopped after autosave. Replacing the install cannot save edits.
    bad = lab / "damaged.tar.gz"
    bad.write_bytes(b"damaged")
    run(installer, "--archive", bad, "--workspace", other, reject="Archive differs")
    fail_before_rename()
    late_change("prepare")
    assert (app / "late-file").read_text() == "keep"
    (app / "late-file").unlink()
    assert before == app.stat().st_ino and all(path.exists() for path in paths)
    assert path.read_bytes() == initial
    run(installer, "--workspace", other)
    assert before != app.stat().st_ino and json.loads((app / "install.json").read_text())["workspace"] == str(other)
    assert (app / "bloodos").read_bytes() == Path("out/bloodos").read_bytes()
    late_change("publish")
    assert any(path.read_text() == "keep" for path in data.glob(".bloodos-stage-*/bloodos-linux-x86_64/late-file"))
    print("ok    rejected damaged upgrade, preserved late writes, and switched the verified install")

    assert path.read_bytes() == initial
    with installed(other, default=True) as w:
        recovery.new_draft(peer)

        def second():
            result = checkpoint(other)
            if result and len(result[1]["tabs"]) == 1 and result[1]["tabs"][0]["draft"] == peer:
                return result[0]
        other_path = ui.wait("other default checkout", second)
        ui.evidence(w, "02-other")
    assert path.read_bytes() == initial
    other_bytes = other_path.read_bytes()
    verify_project("03-upgraded", saved, default=False)
    assert other_path.read_bytes() == other_bytes

    prior = path.read_bytes()
    run(older, "--workspace", project)
    assert (app / "bloodos").read_bytes() == (previous / "out/bloodos").read_bytes()
    assert path.read_bytes() == prior and json.loads((app / "install.json").read_text())["workspace"] == str(project)
    verify_project("04-rolled-back", saved, default=True)
    assert other_path.read_bytes() == other_bytes
    return {p: p.read_bytes() for p in (path, other_path)}


wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
try:
    time.sleep(.4)
    with installed(relative, cwd=relative):
        pass
    with installed(other):
        pass
    assert not runtime(project).exists()
    with installed(project, menu=True):
        pass
    print("ok    menu, absolute and relative CLI overrides, stale PWD and restricted desktop PATH")
    retained = upgrades()
finally:
    wm.terminate()
    wm.wait(timeout=5)
print("ok    preserved drafts and split layout across update and rollback")

(app / "extra").write_text("foreign")
run(uninstaller, reject="modified files")
assert (app / "extra").read_text() == "foreign"
(app / "extra").unlink()
entry.unlink()
entry.write_text("foreign")
run(uninstaller, reject="changed or missing link")
assert entry.read_text() == "foreign" and command.exists()
entry.unlink()
# A trailing /. changes a file link even though pathlib drops it.
changed = str(app / "bloodos.desktop") + "/."
os.symlink(changed, entry)
run(installer, "--workspace", other, reject="changed or missing link")
assert os.readlink(entry) == changed
entry.unlink()
entry.symlink_to(app / "bloodos.desktop")
late_launcher_change("uninstall", "changed or missing link")
late_launcher_change("symlink", "changed or missing link")
late_launcher_change("collision", "Preserved at")
print("ok    preserved late launcher replacements during rollback and uninstall")
marker = lab / "state/bloodos/device/preserve"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("unsaved")
host_file = runtime(project).parent / "preserve"
host_file.write_text("history")
run(uninstaller)
assert not app.exists() and not any(os.path.lexists(path) for path in paths)
assert all(path.read_bytes() == saved for path, saved in retained.items())
assert marker.read_text() == "unsaved" and project.is_dir() and host_file.read_text() == "history"
print("ok    protected foreign content, uninstalled owned files and preserved recovery")

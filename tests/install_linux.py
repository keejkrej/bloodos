"""Exercise the local Linux installer, menu and CLI only in a private test home."""

import hashlib
import json
import os
from pathlib import Path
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


def inspect(workspace, menu=False, *, cwd=None):
    # The graphical environment lacks our private Node bin. The launcher
    # should find the Node selected at installation without copying the PATH.
    env = dict(os.environ, PATH="/usr/bin:/bin")
    argument = workspace if cwd is None else "."
    if cwd is not None:
        env["PWD"] = str(project)  # Deliberately stale and equal to the saved default.
    client = None
    try:
        if menu:
            sp.run(["gtk-launch", app_id], cwd=lab, env=env, check=True, timeout=10)
        else:
            client = sp.Popen([command, "--workspace", argument], cwd=cwd or lab, env=env)
        until = time.monotonic() + 20
        while time.monotonic() < until:
            window = sp.run(["xdotool", "search", "--onlyvisible", "--name", "^BloodOS$"],
                            text=True, capture_output=True)
            if window.stdout and runtime(workspace).is_file():
                pid = int(run("xdotool", "getwindowpid", window.stdout.splitlines()[0]))
                proc = Path("/proc") / str(pid)
                assert (proc / "exe").resolve() == app / "bloodos"
                assert (proc / "cmdline").read_bytes().split(b"\0")[1:] == [b"--workspace", os.fsencode(argument), b""]
                assert not (lab / "unwanted").exists()
                return
            time.sleep(.1)
        raise TimeoutError("Installed window and host did not start")
    finally:
        # Match only executables running from the disposable installation.
        for executable in [app / "bloodos", app / "bloodcode"]:
            for path in Path("/proc").glob("[0-9]*/exe"):
                if path.resolve() == executable:
                    try:
                        os.kill(int(path.parent.name), signal.SIGTERM)
                    except ProcessLookupError:
                        pass
        if client:
            client.wait(timeout=5)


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
wm = sp.Popen(["openbox", "--sm-disable"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
try:
    time.sleep(.4)
    inspect(relative, cwd=relative)
    inspect(other)
    assert not runtime(project).exists()
    inspect(project, menu=True)
finally:
    wm.terminate()
    wm.wait(timeout=5)
print("ok    menu, absolute and relative CLI overrides, stale PWD and restricted desktop PATH")

before = app.stat().st_ino
bad = lab / "damaged.tar.gz"
bad.write_bytes(b"damaged")
run(installer, "--archive", bad, "--workspace", other, reject="Archive differs")
fail_before_rename()
late_change("prepare")
assert (app / "late-file").read_text() == "keep"
(app / "late-file").unlink()
assert before == app.stat().st_ino and all(path.exists() for path in paths)
run(installer, "--workspace", other)
assert before != app.stat().st_ino and json.loads((app / "install.json").read_text())["workspace"] == str(other)
late_change("publish")
assert any(path.read_text() == "keep" for path in data.glob(".bloodos-stage-*/bloodos-linux-x86_64/late-file"))
print("ok    rejected damaged upgrade, preserved late writes, and switched the verified install")

(app / "extra").write_text("foreign")
run(uninstaller, reject="modified files")
assert (app / "extra").read_text() == "foreign"
(app / "extra").unlink()
entry.unlink()
entry.write_text("foreign")
run(uninstaller, reject="changed or missing link")
assert entry.read_text() == "foreign" and command.exists()
entry.unlink()
entry.symlink_to(app / "bloodos.desktop")
marker = lab / "state/bloodos/device/preserve"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("unsaved")
host_file = runtime(project).parent / "preserve"
host_file.write_text("history")
run(uninstaller)
assert not app.exists() and not any(os.path.lexists(path) for path in paths)
assert marker.read_text() == "unsaved" and project.is_dir() and host_file.read_text() == "history"
print("ok    protected foreign content, uninstalled owned files and preserved recovery")

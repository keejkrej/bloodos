"""Optional real OpenSSH smoke, driven by scripts/test-desktop --ssh."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import socket
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
import desktop as ui
import recovery
from project_search import find, selected

LAB = Path.home().parent
DEV = LAB / "devbox"
CHECKOUT = DEV / "checkout"
ALIAS = "bloodos-fixture"
OTHER_ALIAS = "bloodos-other"
PROMPT = "Check approval recovery"
SSH = Path("/usr/bin/ssh")
SSHD = Path("/usr/sbin/sshd")
FORWARDS = []
COLOR = (40, 84, 67)


class Preview(ui.Preview):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path != "/check":
            self.send_error(404)
            return
        FORWARDS.append(self.headers["Host"])
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<!doctype html><title>Remote preview</title>
            <style>body{background:#285443;color:white;font:18px sans-serif;padding:2em}</style>
            <h1>On the devbox</h1><p>Reached through the SSH forward.</p>""")


def executable(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body)
    path.chmod(0o700)


@contextmanager
def authorization_dir():
    # StrictModes checks each parent through the account home. Place only
    # the fixture public key here. Never read or edit ~/.ssh.
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    try:
        if home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o022:
            raise SystemExit("OpenSSH requires a user-owned home without group or public write access.")
        directory = TemporaryDirectory(prefix=".bloodos-test-ssh-", dir=home)
    except OSError as error:
        raise SystemExit("Cannot create the temporary public-key directory in the account home.") from error
    with directory as path:
        yield Path(path)
    assert not Path(path).exists()


@contextmanager
def devbox(log, preview, keys):
    if os.getuid() == 0 or not SSHD.is_file() or not SSH.is_file() or not shutil.which("ssh-keygen"):
        raise SystemExit("Run as a regular user with OpenSSH client and server installed.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if LAB.stat().st_uid != os.getuid() or LAB.stat().st_mode & 0o077:
        raise SystemExit("Expected a private test directory owned by this user.")
    DEV.mkdir(mode=0o700)
    CHECKOUT.mkdir()
    # Keep both commands in the interactive shell. Gate their completion on
    # the test disconnecting, so only a new snapshot can show the result.
    (DEV / ".bashrc").write_text(r"""
[[ $- == *i* ]] || return
unset HISTFILE
PS1='devbox $ '
gate() {
    local until=$((SECONDS + 30))
    while [[ ! -e $1 ]]; do
        (( SECONDS < until )) || exit 1
        sleep .05
    done
}
printf '\e[48;2;40;84;67m  Ready  \e[0m\n'
probe() {
    echo $$ >> first
    gate release-probe
    printf '\e[48;2;70;90;160m  Completed offline  \e[0m\n'
    touch completed
}
finish() {
    echo $$ >> second
    gate release-finish
    exit
}
""")
    (CHECKOUT / "remote.txt").write_text("Devbox only\nOregano fixture\n")
    sp.run(["git", "init", "-q"], cwd=CHECKOUT, check=True)
    sp.run(["git", "add", "remote.txt"], cwd=CHECKOUT, check=True)
    sp.run(["git", "-c", "user.name=Smoke", "-c", "user.email=smoke@example.invalid",
            "commit", "-qm", "Remote fixture"], cwd=CHECKOUT, check=True)
    install = DEV / ".local/share/bloodos"
    install.mkdir(parents=True)
    shutil.copytree(ui.ROOT / "out/host", install / "host")
    (install / "bloodcode").symlink_to(ui.ROOT / "out/bloodcode")
    (DEV / "ssh-preview").write_text(f"http://localhost:{preview}/check")
    for name in ["server", "client"]:
        sp.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture", "-f", LAB / name], check=True)
    (LAB / "known").write_text(f"[127.0.0.1]:{port} " + (LAB / "server.pub").read_text())
    shutil.copyfile(LAB / "client.pub", keys / "client.pub")
    user = pwd.getpwuid(os.getuid()).pw_name
    (LAB / "client.conf").write_text(f"""Host {ALIAS} {OTHER_ALIAS}
    HostName 127.0.0.1
    Port {port}
    User {user}
    IdentityFile {LAB}/client
    IdentityAgent none
    IdentitiesOnly yes
    StrictHostKeyChecking yes
    UserKnownHostsFile {LAB}/known
    GlobalKnownHostsFile /dev/null
    UpdateHostKeys no
""")
    # Keep both ends away from user ssh config, provider accounts and services.
    executable(LAB / "bin/ssh", f'exec {SSH} -F {LAB}/client.conf "$@"\n')
    # Simulate the same requested checkout path on two machines. Only the
    # fixture SSH command resolves that path to the separate devbox tree.
    requested = base64.urlsafe_b64encode(os.fsencode(ui.PROJECT)).decode().rstrip("=")
    encoded = base64.urlsafe_b64encode(os.fsencode(CHECKOUT)).decode().rstrip("=")
    command = f"exec node ~/.local/share/bloodos/host/client.mjs --remote-root {requested}"
    # Count attempted mutations across connections, including rejected replays.
    # The relay emits each complete JSON reply in one stdout.write call.
    (DEV / "observe.mjs").write_text("""
import { appendFileSync, existsSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { createInterface } from "node:readline"

// Drop only the live PTY stream. Keep SSH, the service and the shell alive.
// On Retry, allow the relay to acknowledge attach but delay the snapshot.
function afterMarker(file, run) {
    const timer = setInterval(() => {
        if (!existsSync(file)) return
        clearInterval(timer)
        run()
    }, 25)
    timer.unref()
}
globalThis.WebSocket = class extends WebSocket {
    send(line) {
        const { tag, id } = JSON.parse(line)
        if (tag === "terminal.attach" && existsSync("held-input")) {
            if (existsSync("fail-stream")) {
                afterMarker("resume-stream", () => super.send(line))
                return
            }
            afterMarker("fail-stream", () => {
                super.send(JSON.stringify({ _tag: "Interrupt", requestId: id }))
                const exit = { _tag: "Exit", requestId: id, exit: { _tag: "Failure", cause: [] } }
                this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(exit) }))
            })
        }
        super.send(line)
    }
}

let muted, heldInput
createInterface({ input: process.stdin }).on("line", line => {
    const { op, query, path, session, id, data, reply } = JSON.parse(line)
    if (process.env.BLOODOS_READ_ONLY === "1" &&
        !["sessions.list", "file.read", "file.search", "file.searchContents", "chat.attach", "chat.detach", "chat.diff"].includes(op))
        appendFileSync("reader-mutations", "m")
    if (op === "file.searchContents" && query === "oregano") writeFileSync("searched", "")
    if (op === "file.read" && path === "remote.txt") writeFileSync("read", "")
    if (op === "file.write") appendFileSync("writes", "w")
    if (op === "terminal.open" || op === "terminal.attach") {
        appendFileSync("shell-attempts", op === "terminal.open" ? "o" : "a")
        if (!existsSync("shell")) writeFileSync("shell", session)
    }
    if (op === "terminal.input" && !reply) {
        // Count all user bytes, including any replay before validation.
        appendFileSync("keys", "i".repeat(Buffer.byteLength(data)))
        if (data === "\\r") {
            appendFileSync("submissions", "s")
            if (existsSync("hold-input")) heldInput = id
        }
    }
    if (op === "chat.send" || op === "chat.approve") {
        appendFileSync("chat-attempts", op === "chat.send" ? "s" : "a")
        if (existsSync("hold-" + op)) {
            muted = session
            if (op === "chat.send") writeFileSync("thread", session, { flag: "wx" })
        }
    }
})
const send = process.stdout.write.bind(process.stdout)
process.stdout.write = (line, ...args) => {
    const { op, path, ok, session, event, approvals, messages, status, id, reset, terminals, readOnly } = JSON.parse(line)
    if (event === "ready") writeFileSync("access", readOnly ? "reader" : "writer")
    if (op === "terminal.input" && ok && id === heldInput) {
        renameSync("hold-input", "held-input")
        return true
    }
    if (event === "terminal.output" && reset && session === readFileSync("shell", "utf8"))
        appendFileSync("snapshots", "s")
    if (event === "terminal.error" && session === readFileSync("shell", "utf8"))
        writeFileSync("stream-error", "")
    if (op === "terminal.attach" && ok && existsSync("fail-stream"))
        writeFileSync("retry-ack", "")
    if (op === "sessions.list" && ok && existsSync("shell") && !terminals.length)
        writeFileSync("stopped", "")
    if (op === "file.write" && path === "remote.txt" && ok && existsSync("hold")) {
        renameSync("hold", "held")
        return true
    }
    // Hide the stream as well as the receipt until a fresh SSH connection.
    if (muted && session === muted && ok && (op === "chat.send" || op === "chat.approve") && existsSync("hold-" + op)) {
        renameSync("hold-" + op, "held-" + op)
        return true
    }
    if ((event === "chat.state" || event === "chat.delta") && existsSync("thread") && session === readFileSync("thread", "utf8")) {
        if (session === muted) {
            if (approvals.length === 1) writeFileSync("approval-issued", "")
            if (status === "idle" && !approvals.length && existsSync("decisions")) writeFileSync("turn-ended", "")
            return true
        }
        if (event === "chat.state") {
            if (approvals.length === 1) writeFileSync("pending", "")
            if (!approvals.length && status === "idle" && messages.map(m => m.role).join() === "user,assistant")
                writeFileSync("resolved", "")
        }
    }
    return send(line, ...args)
}
""")
    executable(LAB / "relay", f'''cd {DEV}
[ "$HOME" = "{DEV}" ]
[ "$SSH_ORIGINAL_COMMAND" = "{command}" ]
reader=0
if [ -f read-only ]; then reader=1; fi
exec env -i HOME={DEV} USER=fixture LOGNAME=fixture PATH={LAB}/bin:/usr/bin:/bin \\
  BLOODOS_READ_ONLY=$reader \\
  BLOODOS_HOME={DEV}/state BLOODOS_MODEL=stand-in LANG=C.UTF-8 SHELL=/bin/bash \\
  node --import ./observe.mjs {install}/host/client.mjs --remote-root {encoded}
''')
    (LAB / "server.conf").write_text(f"""ListenAddress 127.0.0.1
Port {port}
LogLevel ERROR
PidFile {LAB}/sshd.pid
HostKey {LAB}/server
AuthorizedKeysFile {keys.name}/client.pub
StrictModes yes
AllowUsers {user}
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
PermitUserRC no
PermitTTY no
AllowAgentForwarding no
AllowTcpForwarding local
PermitOpen 127.0.0.1:{preview}
AllowStreamLocalForwarding no
SetEnv HOME={DEV} BASH_ENV=/dev/null ENV=/dev/null
ForceCommand {LAB}/relay
""")
    daemon = sp.Popen([SSHD, "-D", "-e", "-f", LAB / "server.conf"], stderr=log)
    try:
        def listening():
            if daemon.poll() is not None:
                raise RuntimeError("Private sshd exited. Check the evidence log for local OpenSSH requirements.")
            return (LAB / "sshd.pid").exists()
        ui.wait("private loopback SSH daemon", listening, timeout=4)
        os.environ.update(BLOODOS_SSH=ALIAS, BLOODOS_FORWARD_PORT=str(preview))
        yield
    finally:
        if daemon.poll() is None:
            daemon.terminate()
            daemon.wait(timeout=4)
        local = ui.STATE
        ui.STATE = DEV / "state"
        try:
            processes = [json.loads(p.read_text())["pid"] for p in
                         ui.STATE.glob("workspaces/*/userdata/server-runtime.json")]
            ui.stop_service()
            ui.wait("remote service teardown", lambda: not any(
                Path(f"/proc/{pid}/exe").exists() for pid in processes), timeout=5)
        finally:
            ui.STATE = local


def check_persistence(log):
    request = dict(id=1, op="sessions.list")
    p = sp.run(["node", ui.ROOT / "out/host/client.mjs", "--workspace", ui.PROJECT],
               input=json.dumps(request) + "\n", text=True, stdout=sp.PIPE, stderr=log, timeout=20)
    rows = [json.loads(line) for line in p.stdout.splitlines()]
    assert rows and rows[0].get("workspace") == str(CHECKOUT), "Remote checkout not confirmed"
    assert rows[1]["event"] == "agent.forward" and rows[1]["localPort"] != rows[1]["remotePort"]
    assert rows[1]["remotePort"] == int(os.environ["BLOODOS_FORWARD_PORT"])
    assert len(rows[2]["chats"]) == 2
    assert rows[2]["terminals"] == [], "Stopped terminal restarted"
    assert (DEV / "thread").read_text() in {c["session"] for c in rows[2]["chats"]}
    assert any((DEV / "state").glob("workspaces/*/userdata/server-runtime.json"))
    assert not any(ui.STATE.glob("workspaces/*/userdata/server-runtime.json"))
    print("PASS fresh OpenSSH connection recovered the remote chat, service state only on devbox")


def transport(pid):
    for child in ui.family(pid):
        try:
            if not Path(f"/proc/{child}/exe").samefile(SSH):
                continue
            args = Path(f"/proc/{child}/cmdline").read_bytes().decode().split("\0")
            if os.environ["BLOODOS_SSH"] in args and str(LAB / "client.conf") in args and "-L" in args:
                return child, int(args[args.index("-L") + 1].split(":")[1])
        except (FileNotFoundError, ProcessLookupError):
            pass


def wait_for_teardown(client):
    ui.wait("desktop SSH teardown", lambda: not Path(f"/proc/{client}/exe").exists(), timeout=5)


def disconnect(app, w, connection):
    fd = os.pidfd_open(connection[0])
    try:
        if transport(app.pid) != connection:
            raise RuntimeError("Fixture SSH transport changed")
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    finally:
        os.close(fd)
    ui.wait("disconnection", lambda: not recovery.online(w))


def interrupted_saves(app, w, connection):
    file = CHECKOUT / "remote.txt"
    first, draft, outside = "Submitted", "Submitted and edited", "Another client"

    def save_without_reply(text, count):
        (DEV / "hold").touch()
        ui.key("ctrl+s")
        ui.wait("withheld successful write reply", (DEV / "held").exists)
        (DEV / "held").unlink()
        assert file.read_text() == text and (DEV / "writes").read_text() == "w" * count

    def reconnect():
        (DEV / "read").unlink()
        ui.command("Reconnect workspace")
        ui.wait("remote file reread", lambda: (DEV / "read").exists() and recovery.online(w))
        recovery.copy_all(draft)
        return ui.wait("replacement SSH connection", lambda: transport(app.pid))

    ui.key("ctrl+a")
    ui.type_text(first)
    save_without_reply(first, 1)
    ui.type_text(" and edited")
    recovery.copy_all(draft)
    disconnect(app, w, connection)
    path = recovery.checkpoint("newer offline draft", lambda tabs: recovery.draft(tabs, draft))
    recovery.copy_all(draft)
    ui.key("ctrl+s")  # Offline Save must not be queued for reconnect.

    def editor():
        return next(t for t in recovery.snapshot(path) if t.get("path") == file.name)

    def button(x):
        # Compare the button's inset edge with the surrounding conflict bar.
        image = ui.screen(w)
        return image.getpixel((x, 119)) != image.getpixel((1189, 119))

    original = editor()["revision"]
    connection = reconnect()
    ui.wait("submitted text becomes new baseline", lambda: editor()["revision"] != original)
    assert editor()["draft"] == draft and file.read_text() == first
    assert (DEV / "writes").read_text() == "w", "Uncertain save replayed"
    ui.evidence(w, "00-reconciled")

    # Lose another acknowledgement, then let a different writer win before
    # reconnect. This time the reread must require explicit conflict review.
    baseline = editor()["revision"]
    save_without_reply(draft, 2)
    disconnect(app, w, connection)
    file.write_text(outside)
    connection = reconnect()
    ui.wait("View disk button", lambda: button(1174))
    ui.key("ctrl+s")
    ui.evidence(w, "00-conflict")
    ui.x("mousemove", "--window", w, 1140, 118, "click", 1)  # View disk
    ui.wait("View draft button", lambda: button(1003))
    ui.evidence(w, "00-disk")
    ui.x("mousemove", "--window", w, 1140, 118, "click", 1)  # Keep draft
    ui.wait("reviewed revision adopted", lambda: editor()["revision"] != baseline)
    assert editor()["draft"] == draft and file.read_text() == outside
    assert (DEV / "writes").read_text() == "ww", "Unreviewed conflict write"
    ui.key("ctrl+s")
    ui.wait("explicit save acknowledged", lambda: not editor()["dirty"])
    assert file.read_text() == draft and (DEV / "writes").read_text() == "www"
    print("PASS lost SSH save replies, later edits, no replay, explicit conflict resolution")
    return connection


def reconnect_as(app, w, mode):
    # Keep sending the same desktop SSH command. Only the fixture host
    # changes the new connection's effective access.
    if mode == "reader":
        (DEV / "read-only").touch()
    else:
        (DEV / "read-only").unlink()
    (DEV / "read").unlink()
    (DEV / "access").unlink()
    ui.command("Reconnect workspace")
    ui.wait(mode + " handshake and refreshed file", lambda: (DEV / "read").exists() and recovery.online(w))
    assert (DEV / "access").read_text() == mode
    return ui.wait("replacement SSH connection", lambda: transport(app.pid))


def access_change(app, w, connection, prompt, approval_visible):
    # Keep an approval pending and a shell running throughout. Only the
    # devbox changes the effective access of the next connection.
    editor, followup = "Unsaved local edit", "Local followup"
    prior = (CHECKOUT / "remote.txt").read_bytes()
    ui.command("remote.txt")
    ui.key("ctrl+a")
    ui.type_text(editor)
    recovery.copy_all(editor)
    ui.command("Verify the workspace service")
    ui.type_text(followup)
    recovery.copy_all(followup)
    ui.command("new terminal")
    ui.wait("ready remote PTY", lambda: (DEV / "snapshots").exists() and ui.screen(w).getpixel((265, 74)) == COLOR)
    key = (DEV / "shell").read_text()
    path = recovery.checkpoint("live terminal", lambda tabs: any(t.get("key") == key for t in tabs))
    terminal = next(t for t in recovery.snapshot(path) if t.get("key") == key)
    title = f"Terminal {terminal['id']}"
    status = (45, 746, 212, 767)
    writable = ui.screen(w).crop(status)

    def paste_dialog():
        # The confirmation title sits over a blank part of this fixture PTY.
        return ui.screen(w).crop((337, 140, 605, 174)).getextrema()[0][1] > 120

    ui.key("ctrl+shift+v")
    ui.wait("writable SSH paste confirmation", paste_dialog)
    ui.evidence(w, "07-writable-paste")
    ui.key("Escape")
    ui.wait("paste cancelled", lambda: not paste_dialog())

    def reconnect(mode):
        disconnect(app, w, connection)
        (DEV / "pending").unlink()
        replacement = reconnect_as(app, w, mode)
        ui.wait("refreshed pending approval", (DEV / "pending").exists)
        image = ui.screen(w)
        assert len(FORWARDS) == 2 and image.getpixel((27, 728)) != image.getpixel((27, 756))
        return replacement

    connection = reconnect("reader")
    ui.wait("read-only status above retained terminal output", lambda:
            ui.screen(w).getpixel((265, 110)) == COLOR and ui.screen(w).crop(status) != writable)
    ui.evidence(w, "07-reader-terminal")
    ui.key("ctrl+shift+v")
    time.sleep(.25)
    assert not paste_dialog() and ui.screen(w).getpixel((265, 110)) == COLOR
    ui.type_text("blocked")
    ui.key("Return")
    ui.key("ctrl+shift+t")
    ui.command("remote.txt")
    recovery.copy_all(editor)
    ui.key("ctrl+s")
    ui.command("Verify the workspace service")
    recovery.copy_all(followup)
    ui.key("Return")
    recovery.copy_all(followup)
    ui.command(prompt)
    recovery.copy_all(prompt)
    assert not approval_visible()
    ui.evidence(w, "07-reader-approval")
    ui.x("mousemove", "--window", w, 1010, 640, "click", 1)  # former Allow once
    # Require the relay to receive another read after the attempted mutations.
    (DEV / "searched").unlink()
    ui.key("ctrl+shift+f")
    ui.type_text("oregano")
    ui.wait("read-only search", (DEV / "searched").exists)
    ui.key("Escape")
    assert (DEV / "snapshots").read_text() == "s" and not (DEV / "reader-mutations").exists()
    connection = reconnect("writer")
    ui.wait("same PTY restored after access change", lambda: (DEV / "snapshots").read_text() == "ss")
    for tab, text in (("remote.txt", editor), ("Verify the workspace service", followup), (prompt, prompt)):
        ui.command(tab)
        recovery.copy_all(text)
    ui.wait("restored writable approval", lambda: approval_visible() and ui.screen(w).crop(status) == writable)
    assert all(recovery.draft(recovery.snapshot(path), text) for text in (editor, followup, prompt))
    assert (CHECKOUT / "remote.txt").read_bytes() == prior and not (DEV / "keys").exists()
    assert (DEV / "chat-attempts").read_text() == "ss" and not (DEV / "reader-mutations").exists()
    print("PASS read-only SSH reconnect, local drafts retained, no blocked actions replayed")
    return connection, title


def interrupted_chat(app, w, connection):
    def reconnect(connection, marker):
        disconnect(app, w, connection)
        ui.command("Reconnect workspace")
        ui.wait("reattached " + marker + " chat", lambda: (DEV / marker).exists() and recovery.online(w))
        return ui.wait("replacement SSH connection", lambda: transport(app.pid))

    def approval_visible():
        # Sample inside the blue Allow once button, away from its text.
        r, _, b = ui.screen(w).getpixel((988, 630))
        return b > r + 100

    (DEV / "ssh-approval").touch()
    (DEV / "hold-chat.send").touch()
    prompt = PROMPT
    recovery.new_draft(prompt)
    ui.key("Return")
    ui.wait("withheld prompt receipt", (DEV / "held-chat.send").exists)
    ui.wait("host approval issued", (DEV / "approval-issued").exists)
    connection = reconnect(connection, "pending")
    ui.wait("approval controls restored", approval_visible)
    recovery.copy_all(prompt)
    ui.evidence(w, "07-pending")
    connection, title = access_change(app, w, connection, prompt, approval_visible)
    (DEV / "hold-chat.approve").touch()
    ui.x("mousemove", "--window", w, 940, 640, "click", 1)  # Deny
    ui.wait("withheld decision receipt", (DEV / "held-chat.approve").exists)
    ui.wait("provider received decision", (DEV / "decisions").exists)
    ui.wait("offline turn completed on host", (DEV / "turn-ended").exists)
    connection = reconnect(connection, "resolved")
    recovery.copy_all(prompt)
    # The clipboard still holds the prompt. Only a restored assistant row
    # offers Copy reply here, so require a fresh copy from the desktop.
    ui.wait("Copy reply icon", lambda: ui.screen(w).crop((372, 164, 390, 183)).getextrema()[0][1] > 100)
    ui.x("mousemove", "--window", w, 380, 173, "click", 1)
    ui.wait("restored assistant reply", lambda:
            sp.check_output(["xclip", "-selection", "clipboard", "-o"], timeout=3) == b"Approval declined. No command ran.")
    assert not approval_visible(), "Resolved approval shown again"
    ui.evidence(w, "08-resolved")
    print("PASS lost SSH prompt and approval replies, reattached same chat, draft retained")
    return connection, title


def interrupted_terminal(app, w, connection, title):
    def reconnect():
        ui.command("Reconnect workspace")
        ui.wait("restored SSH workspace", lambda: recovery.online(w))
        return ui.wait("replacement SSH connection", lambda: transport(app.pid))

    def painted(color):
        return color in ui.screen(w).crop((260, 56, 485, 210)).getdata()

    ui.command(title)
    ui.wait("ready remote PTY", lambda: (DEV / "snapshots").read_text() == "sss" and painted(COLOR))
    (DEV / "hold-input").touch()
    ui.type_text("probe")
    ui.key("Return")
    ui.wait("withheld Return receipt", (DEV / "held-input").exists)
    first = CHECKOUT / "first"
    ui.wait("command started on host", lambda: first.exists() and first.read_text().endswith("\n"))
    shell = int(first.read_text())
    disconnect(app, w, connection)
    ui.type_text("probe")
    ui.key("Return")  # Offline keystrokes must not be queued.
    (CHECKOUT / "release-probe").touch()
    ui.wait("command completed offline", (CHECKOUT / "completed").exists)
    connection = reconnect()
    ui.wait("same PTY restored with offline output", lambda:
            (DEV / "snapshots").read_text() == "ssss" and painted((70, 90, 160)))
    assert (DEV / "submissions").read_text() == "s"
    ui.evidence(w, "09-reattached")

    def retry_visible():
        image = ui.screen(w)
        return image.getpixel((1173, 74)) != image.getpixel((1189, 74))

    (DEV / "fail-stream").touch()
    ui.wait("terminal error and Retry", lambda: (DEV / "stream-error").exists() and retry_visible())
    assert recovery.online(w) and painted((70, 90, 160)), "Lost workspace or terminal history"
    key = (DEV / "shell").read_text()
    recovery.checkpoint("recoverable shell", lambda tabs:
                        any(t.get("key") == key and t["started"] and not t["ended"] for t in tabs))
    ui.evidence(w, "09-unavailable")
    ui.type_text("blocked")
    ui.x("mousemove", "--window", w, 1145, 74, "click", 1)
    ui.wait("retry acknowledged before snapshot", lambda: (DEV / "retry-ack").exists() and not retry_visible())
    ui.type_text("waiting")
    (DEV / "resume-stream").touch()
    # The Ready marker returns to its first row only after the banner clears.
    ui.wait("resumed same PTY", lambda:
            (DEV / "snapshots").read_text() == "sssss" and ui.screen(w).getpixel((265, 74)) == COLOR)
    assert transport(app.pid) == connection, "Retry replaced SSH connection"
    ui.evidence(w, "09-resumed")

    ui.type_text("finish")
    ui.key("Return")
    second = CHECKOUT / "second"
    ui.wait("resumed shell accepts input", lambda: second.exists() and second.read_text().endswith("\n"))
    assert first.read_text() == second.read_text() == f"{shell}\n"
    disconnect(app, w, connection)
    (CHECKOUT / "release-finish").touch()
    ui.wait("shell exited offline", lambda: not Path(f"/proc/{shell}").exists())
    connection = reconnect()
    ui.wait("stopped shell absent on host", (DEV / "stopped").exists)
    recovery.checkpoint("stopped shell in desktop", lambda tabs:
                        any(t.get("key") == key and t["ended"] for t in tabs))
    ui.type_text("probe")
    ui.key("Return")
    ui.evidence(w, "10-stopped")
    assert recovery.online(w) and transport(app.pid) == connection, "Stopped shell lost its SSH connection"
    print("PASS lost SSH command reply, interrupted stream, Retry on same PTY and PID, no replay, stopped shell stays stopped")
    return connection[0]


def desktop(app):
    w = ui.wait("BloodOS", lambda: next(iter(ui.windows()), None))
    ui.focus(w)
    pid, local = ui.wait("SSH connection", lambda: transport(app.pid))
    ui.wait("remote host ready", lambda: any((DEV / "state").glob("workspaces/*/userdata/secrets/bloodos-operator.json")))
    time.sleep(.65)
    assert Path(f"/proc/{app.pid}/cwd").samefile(ui.PROJECT) and not ui.PROJECT.samefile(CHECKOUT)
    assert not (ui.PROJECT / "remote.txt").exists()
    find(w, "oregano", "00-devbox-search")
    selected(b"Oregano")
    ui.check_clipboard((CHECKOUT / "remote.txt").read_bytes())
    assert (DEV / "searched").exists() and (DEV / "read").exists(), "Search or read bypassed the SSH relay"
    print("PASS fixture SSH relay received native search and read for devbox-only file")
    pid, local = interrupted_saves(app, w, (pid, local))
    ui.key("ctrl+n")
    time.sleep(.35)
    ui.type_text("Verify the workspace service")
    ui.key("Return")
    ui.wait("offline provider request", lambda: (DEV / "request").exists())
    time.sleep(.55)
    ui.evidence(w, "01-remote-grant")
    ui.x("mousemove", "--window", w, 799, 340, "click", 1)
    ui.wait("granted preview observation", lambda: (DEV / "verified").exists())
    ui.command("Remote preview")
    visible = lambda: ui.screen(w).getpixel((850, 600)) == COLOR
    ui.wait("forwarded WebKit page", visible)
    assert FORWARDS == [f"127.0.0.1:{local}"]
    # The sidebar status dot and access indicator have the same active color.
    granted = ui.evidence(w, "02-forwarded")
    indicator = granted.getpixel((27, 728))
    assert indicator[1] > 170 and indicator == granted.getpixel((27, 756))
    ui.key("ctrl+l")
    time.sleep(.25)
    ui.check_clipboard((DEV / "ssh-preview").read_bytes())
    disconnect(app, w, (pid, local))
    ui.wait("forward loss removes WebKit page", lambda: not visible())
    time.sleep(.4)
    lost = ui.evidence(w, "03-disconnected")
    assert lost.getpixel((27, 728)) != indicator
    ui.command("Agent access")
    ui.evidence(w, "04-revoked")
    ui.key("Escape")
    reader = reconnect_as(app, w, "reader")
    restricted = ui.evidence(w, "04-reader-reconnected")
    assert restricted.getpixel((27, 728)) == lost.getpixel((27, 728))
    assert not visible() and len(FORWARDS) == 1, "Replayed a retired preview on read-only reconnect"
    disconnect(app, w, reader)
    other, mapped = reconnect_as(app, w, "writer")
    assert other != pid
    ui.wait("restored remote host", lambda: ui.screen(w).getpixel((27, 756)) == indicator)
    time.sleep(.65)
    assert not visible() and len(FORWARDS) == 1, "Replayed a retired preview"
    restored = ui.evidence(w, "05-reconnected")
    assert restored.getpixel((27, 728)) == lost.getpixel((27, 728))
    assert restored.getpixel((27, 756)) == indicator
    ui.key("ctrl+t")
    time.sleep(.35)
    ui.type_text((DEV / "ssh-preview").read_text())
    ui.key("Return")
    ui.wait("explicit reopen", visible)
    assert FORWARDS == [f"127.0.0.1:{local}", f"127.0.0.1:{mapped}"]
    ui.evidence(w, "06-reopened")
    (DEV / "release").touch()
    ui.wait("offline provider finished on devbox", lambda: "The stand-in ran its command (one two)." in
            (DEV / "stand-in.log").read_text())
    print("PASS granted WebKit preview via OpenSSH, disconnect, no replay, explicit reopen")
    connection, title = interrupted_chat(app, w, (other, mapped))
    client = interrupted_terminal(app, w, connection, title)
    ui.command(PROMPT)
    recovery.copy_all(PROMPT)
    alias_checkpoint(ALIAS, PROMPT, split=False)
    return client


def alias_checkpoint(alias, draft, split):
    thread = (DEV / "thread").read_text()

    def saved():
        for path in recovery.STORE.glob("*.json"):
            state = json.loads(path.read_text())
            if state["scope"] != f"ssh:{alias}:{CHECKOUT}":
                continue
            window, = state["windows"]
            if bool(window["secondary"]) != split:
                continue
            if any(t["key"] == thread and t["id"] == window["active"] and t["draft"] == draft
                   for t in state["tabs"]):
                return path, state

    return ui.wait("alias-scoped draft and layout", saved)


def alias_recovery(log):
    # One device, SSH daemon, canonical checkout and live host thread. Only
    # the SSH alias changes. Local drafts and tiling must remain independent.
    first, _ = alias_checkpoint(ALIAS, PROMPT, split=False)
    original = first.read_bytes()
    other = "Second alias draft"
    os.environ["BLOODOS_SSH"] = OTHER_ALIAS
    check_persistence(log)
    with recovery.launch(log) as (app, _):
        client, _ = ui.wait("second alias SSH connection", lambda: transport(app.pid))
        ui.command("Reopen a session")
        ui.type_text(PROMPT)
        ui.key("Return")
        second, state = alias_checkpoint(OTHER_ALIAS, "", split=False)
        assert second != first and len(state["tabs"]) == 1
        ui.type_text(other)
        ui.key("ctrl+t")
        ui.wait("blank browser", lambda: len(recovery.snapshot(second)) == 2)
        ui.command("tile right")
        recovery.copy_all(other)
        alias_checkpoint(OTHER_ALIAS, other, split=True)
        recovery.close(app)
    wait_for_teardown(client)
    assert first.read_bytes() == original

    for alias, text, peer in [(ALIAS, PROMPT, second), (OTHER_ALIAS, other, first)]:
        split = alias == OTHER_ALIAS
        os.environ["BLOODOS_SSH"] = alias
        untouched = peer.read_bytes()
        path, before = alias_checkpoint(alias, text, split)
        (DEV / "resolved").unlink()
        with recovery.launch(log) as (app, w):
            client, _ = ui.wait("restored SSH connection", lambda: transport(app.pid))
            ui.wait("fresh host snapshot of shared chat", (DEV / "resolved").exists)
            recovery.copy_all(text)
            ui.evidence(w, "12-second-alias" if split else "11-first-alias")
            # Require a fresh write before comparing handles and window layout.
            ui.key("End")
            ui.type_text(" edited")
            restored, after = alias_checkpoint(alias, text + " edited", split)
            assert restored == path and before["windows"] == after["windows"]
            for old, new in zip(before["tabs"], after["tabs"], strict=True):
                assert all(old[k] == new[k] for k in ("id", "key", "app", "window", "path", "dirty"))
                if old["id"] != before["windows"][0]["active"]:
                    assert old["draft"] == new["draft"]
            recovery.crash(app)
        wait_for_teardown(client)
        assert peer.read_bytes() == untouched
    assert len(FORWARDS) == 2, "Restored preview navigated automatically"
    print("PASS two SSH aliases share host chat history but restore separate drafts and layouts")


with ui.workspace(Preview) as (log, port), authorization_dir() as keys, devbox(log, port, keys):
    with ui.client(log, ui.PROJECT) as app:
        client = desktop(app)
    wait_for_teardown(client)
    check_persistence(log)
    alias_recovery(log)
    assert (DEV / "shell-attempts").read_text() == "oaaaa" and (DEV / "snapshots").read_text() == "sssss"
    assert not (DEV / "reader-mutations").exists()
    assert (DEV / "submissions").read_text() == "ss" and (DEV / "keys").stat().st_size == len("probe\rfinish\r")
    assert (DEV / "writes").read_text() == "www", "Unexpected write after conflict resolution"
    assert (DEV / "chat-attempts").read_text() == "ssa", "Unexpected prompt or decision replay"
    assert (DEV / "turns").read_text() == "t" and (DEV / "decisions").read_text() == "d"
print("PASS private SSH daemon, desktop transport, remote service and public key cleaned up")

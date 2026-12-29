# BloodOS host on Linux

The shell owns a small JSON-lines client. The client attaches to an independent BloodCode service for one canonical checkout. Closing the shell disconnects subscriptions and revokes agent tools. The service, its chat history and live terminal processes stay on the workspace machine.

## Build and check

Use the repository's `scripts/build` for the whole application. The host can also be built on its own with the pinned Blood compiler, a C compiler, SQLite development libraries, Git and Node 22.4 or newer. Point `BLOODCODE_SRC` at a local copy of the Blood rewrite of BloodCode if it is outside `../bloodcode`. The build reads the exact commit pinned in `host/build`. It applies `host/codex.patch` only to a temporary archive, leaving the fork and its working changes untouched.

```sh
BLOOD_BIN="$PWD/scripts/blood" host/build
node host/test/run.mjs
```

The check launches the real service with a disposable user directory and Git checkout. It exercises the pinned offline provider fixture with a test approval and MCP call. No login, public URL or paid provider is involved. It also checks read-only scopes directly against the authenticated server. It stops only the fixture service.

## Local and remote use

Run the desktop with `scripts/run --workspace /absolute/path/to/checkout`. On the workspace machine, install and sign in to Codex for real conversations. A sign-in failure leaves editor and terminal access available. The first message uses the available default model, with `BLOODOS_MODEL` as an optional override in the host environment.

For a remote checkout, put the matching `out/bloodcode` binary and `out/host/` directory in `~/.local/share/bloodos/` on the devbox. Node must be on the non-interactive SSH path. Configure a trusted SSH alias, a verified host key and key-based login. BloodOS runs the same client there via SSH stdio. The remote bearer stays on that machine. There is no local fallback on SSH failure.

```sh
BLOODOS_SSH=devbox scripts/run --workspace /srv/src/project
BLOODOS_SSH=devbox BLOODOS_FORWARD_PORT=3000 scripts/run --workspace /srv/src/project
```

The second command explicitly requests a preview of the devbox service on `127.0.0.1:3000`. OpenSSH must bind a fresh device loopback port before the relay announces it. The desktop maps the specified HTTP loopback origin to that port and handles page permission. Forwarding ends with this connection. Use a dedicated alias without additional SSH config forwards. Do not expect a dev server's unrelated absolute loopback links to work through this single-port tunnel.

## State and trust

The default state directory is `~/.local/state/bloodos/workspaces/<sha256-of-realpath>`. Set `BLOODOS_HOME` on the workspace machine to replace the prefix above `workspaces`. Each checkout has a separate service bound to a dynamic loopback port. Its owner-only directory contains `userdata/server-runtime.json` with its PID and origin, and `userdata/secrets/` with scoped credentials. To intentionally stop a service, verify the recorded PID belongs to the expected BloodCode command and base directory before sending SIGTERM. This ends its PTYs. Restart the service after upgrading the server, changing the provider environment or switching daemon configuration.

The local account or authenticated SSH account owns the workspace. This is a trusted single-user design. A user with shell access can act as that account. The JSON client derives file paths from the granted root and rejects absolute, escaping and out-of-scope requests. Saves require the entire UTF-8 revision. Concurrent external writes can still race an in-place save.

Use `BLOODOS_READ_ONLY=1` for a reduced-scope client. The server independently checks grants. This option does not restrict another shell under the same account. A minimal headless check after working in a checkout is

```sh
printf '%s\n' '{"id":1,"op":"sessions.list"}' \
  | BLOODOS_READ_ONLY=1 node out/host/client.mjs --workspace "$PWD"
```

Once connected, send one JSON object per line. Each request carries an `id`, `op` and a `session` handle when applicable. Replies echo those fields and include `ok`, plus `code` and `error` on failure. Asynchronous events use `event`. Never replay an unacknowledged mutation automatically.

- `file.search` takes `query`. `file.read` takes `path`. `file.write` also requires `text` and its base `revision`. Truncated reads have no usable revision.
- `terminal.open` launches a new handle. Use `terminal.attach` for reconnects. A fresh snapshot replaces prior history with at most the newest 1 MiB, leaving room for JSON escaping. `terminal.detach` ends a subscription. Only `terminal.close` explicitly terminates the shell.
- `chat.send` starts a turn in approval-required mode. `chat.attach` subscribes to an existing conversation and `chat.detach` ends that subscription and its device grants. `chat.state` carries recent messages, tool summaries and pending approvals. Use `chat.approve` with the pending `requestId` and boolean `allow`. `chat.diff` reads completed checkpoints. `chat.stop` interrupts the current turn.

## Device tools

The Codex launcher supplies a standard stdio MCP worker only for a turn sent through the desktop relay. A one-use secret authenticates the worker over a Linux abstract Unix socket. The relay checks the actual BloodCode run and user message on every call and reply. Only the initiating device can receive the request. The desktop separately grants or denies each new target. Tool names and argument schemas live in `tools.mjs`.

The tool surface covers Browser tab opening, observation, clicks, filling, scrolling and waiting, plus the clean BloodEdit view's Find controls. It excludes general input, shell commands, screenshots and clipboard access. Requests expire in 50 seconds. Reconnecting cannot recover an old grant. A running provider may finish without the desktop, but device controls require a new turn and permission.

The desktop bridge currently targets Linux with glibc. It caps each transport record at 8 MiB, editor text at 1 MiB and the displayed chat projection at the most recent 250 messages or 256 Ki UTF-16 units. BloodCode retains the conversation independently.

# BloodOS

BloodOS is a native [Blood](https://github.com/anomalyco/blood) desktop for development. A chat, an open file, a terminal and a web page are peer [app sessions](docs/spec.md#app-sessions). Each has its own vertical tab. Drag a tab out to give it a native window, or tile two tabs when you want to see both.

**Linux developer preview.** The desktop uses a pinned BloodCode host, a provisional native editor and the system WebView. The full BloodEdit integration, native Wayland Browser support, Windows and macOS are still ahead. See the [MVP release checks](docs/mvp.md#release-checks) for the target behavior.

## Build and run locally

1. On x86-64 Linux, install the [native prerequisites](docs/toolchain.md#prerequisites), including Clang and LLD 21 and Node 22.4+ with WebSocket support. Use X11 or Xwayland with `DISPLAY`, a session bus and Vulkan. Browser needs WebKitGTK 4.1, GTK 3, Python GI for `/usr/bin/python3` and a working WebKit sandbox.
2. Place an existing clone of the [BloodCode fork](https://github.com/keejkrej/bloodcode) at `../bloodcode`, or export `BLOODCODE_SRC` with its absolute path. Its Git history must include the [pinned commit](host/build). The build patches a temporary archive and leaves your clone untouched.
3. From the BloodOS repository root, build and open this checkout.

```sh
scripts/build
scripts/run --workspace "$PWD"
```

The first build needs network access. It calls `scripts/setup-linux` to cache Blood 0.0.20, wgpu-native 29.0.1.1 and fonts, fetches the locked desktop packages and puts the desktop and matching host in `out/`. Running the built bundle requires the runtime dependencies but no source clone. Sign in to Codex on the host for live agent turns. You can try the following workflow without a provider.

## Package a local preview

From the repository root, build both release binaries and create a private archive.

```sh
scripts/build --release
scripts/package-linux
```

Extract `out/dist/bloodos-linux-x86_64.tar.gz` in a fresh directory. From the extracted folder, run `./launch --workspace /absolute/path/to/checkout`. See the [runtime requirements and notices](docs/toolchain-packaging.md) before moving it to another machine. Keep this archive private. The pinned BloodCode tree has no license file.

## Try the desktop

1. Press `Ctrl+O` to open a file, then `Ctrl+Shift+T` to open a terminal. Run `pwd`. Choose **Tile right** on the file’s sidebar row to see both. Toggle full screen with `F11`.
2. Select the file, then press `Ctrl+N` and type a draft. Press `Ctrl+T` and enter an HTTPS address or an HTTP loopback URL. Select the chat again to return to the draft.
3. Drag the terminal row beyond the window and release, or choose **Move to new window** from its row menu. The same shell moves to a second window.
4. Open the command palette with `Ctrl+Shift+P`. Choose **New workspace** for a fresh desktop, then **Switch to workspace 1** to bring back both windows. Use the palette to group or ungroup sessions, reopen a session or save a screenshot.

A **workspace** is one BloodOS desktop with its own windows. The launch flag `--workspace` selects the *checkout* shared by desktops in this process. Start a separate launch for another worktree. Switching desktops keeps their views in memory. Save edits before quitting. The independent host keeps chat history and running terminals available for reattachment. Stopping that host ends its terminal processes.

## Use a devbox

Install the matching `out/bloodcode` and `out/host/` under `~/.local/share/bloodos/` on a compatible Linux devbox. Follow the [host setup](host/README.md#local-and-remote-use) for Node, SSH key login and host verification. Substitute your SSH alias and an absolute path on that machine.

```sh
BLOODOS_SSH=devbox scripts/run --workspace /srv/src/project
```

The local desktop talks to the remote host over SSH standard input and output. Add `BLOODOS_FORWARD_PORT=3000` for a preview listening on the devbox’s loopback port 3000. The WebView runs on your device.

**Use a trusted account and checkout.** Terminal has the host account’s privileges. Desktop workspaces share access to the checkout. Grant [Browser control](browser/README.md#control-broker) only on trusted previews and take over for sign-in or sensitive actions. Page labels cannot reliably identify every side effect.

## Development

After building, keep the BloodCode clone available for the offline provider fixture.

| Command | What it exercises |
| --- | --- |
| `node host/test/run.mjs` | [Host operations and permissions](host/README.md#build-and-check) |
| [`scripts/test-desktop`](scripts/test-desktop) | Chat, terminal, editing, tear-off, desktop switching, clipboard, WebKit and screenshots |
| [`scripts/test-agent`](scripts/test-agent) | Agent access to editor Find and Browser through the offline provider |
| `scripts/test-desktop --stress` | Synthetic latency and resource samples with 3 and 63 sessions |

The desktop tests use a private display. Install Xvfb, xauth, dbus-run-session, Openbox, xdotool, xwininfo, xclip, Mesa lavapipe and Pillow with XCB support for the system Python. See [Linux developer build](docs/toolchain.md) for focused Blood tests and rendering checks and [Browser integration test](browser/README.md#integration-test) for WebKit.

The [product specification](docs/spec.md), [MVP plan](docs/mvp.md), [design guide](docs/design.md) and [Browser specification](docs/browser.md) describe the intended experience and acceptance criteria.

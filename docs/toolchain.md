# Linux developer build

The current target is x86-64 Linux, tested on Ubuntu 26.04 with Clang and LLD 21. The shell can start on native Wayland. Browser and visible-window capture require X11 or Xwayland. WebKit also needs a session bus. GPU rendering requires a working Vulkan adapter. Mesa lavapipe is useful for CI.

## Prerequisites

Install the native dependencies with the distribution package manager. On Ubuntu the packages are

```sh
sudo apt install build-essential clang-21 lld-21 git curl unzip pkg-config \
  libwayland-dev libxkbcommon-dev libxcb1-dev libxcb-randr0-dev \
  libfontconfig-dev libfreetype-dev libharfbuzz-dev libpng-dev libsqlite3-dev \
  libvulkan1 mesa-vulkan-drivers fonts-dejavu-core \
  python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
```

Install Node 22.4 or newer with WebSocket support on the PATH. The authenticated Codex CLI is needed for live agent runs. Browser additionally requires WebKitGTK 4.1, GTK 3 and Python GI in `/usr/bin/python3`. WebKit needs a functioning process sandbox. Leave it enabled.

BloodOS builds its workspace server from [BloodCode revision `33d56af`](https://github.com/keejkrej/bloodcode/tree/33d56af1064ed472284f7f4a0ea2c297e6d8714f). A fresh clone downloads the public source archive and checks its SHA-256 before extraction. No separate checkout or GitHub credentials are required.

If `../bloodcode` has the pinned commit, the build can use that local copy. To require a specific Git checkout, set `BLOODCODE_SRC` to its absolute path. An explicit checkout missing the pin stops the build. Both paths extract only the server, wire format, SQLite adapter and offline provider fixture. The Codex integration patch applies in a temporary tree. Local edits in the fork stay untouched.

## Build and launch

From the repository root run

```sh
scripts/build
scripts/run --doctor
scripts/run --workspace "$PWD"
```

The default build uses `--dev` for both executables. Use `scripts/build --release` for an optimized desktop and workspace server. The server cache distinguishes build profiles and bundled library paths. On success, `out/build-mode` records the selected flag. The build stages the font licenses in `out/fonts/` and the Blood, OpenCode, T3 Code and wgpu-native notices in `out/licenses/`.

The first build downloads Blood 0.0.20, wgpu-native 29.0.1.1, Inter, IBM Plex Mono and their font licenses into `${XDG_CACHE_HOME:-$HOME/.cache}/bloodos`. Set `BLOODOS_TOOLCHAIN` to an absolute directory to override that location. Downloads are SHA-256 checked. The BloodCode archive is cached in the `sources/` subdirectory when downloaded.

Blood keeps its own package cache. [The desktop lock](../package.lock) and [the server lock](../host/server.lock) pin the package trees. Blood 0.0.20 needs a provenance receipt before `pkg fetch --frozen` succeeds. On a cold cache the build runs the first fetch against temporary copies of the manifests, checks the lock byte for byte and performs frozen verification in the actual workspace. Set `BLOOD_PKG_OFFICIAL_REPO` to a local Blood Git mirror with tag `v0.0.20` if needed.

The setup step uses Python 3 and a checksum-pinned FontTools 4.61.1 wheel to generate static Inter weights 440 and 530. The wheel runs in an isolated Python process with system packages disabled. The generator preserves input timestamps. Both setup and packaging check the resulting files against pinned digests.

For a cached build, run `BLOODOS_OFFLINE=1 scripts/build --release`. Keep the toolchain and Blood package cache, and either the verified source archive or a local Git checkout with the pin. A missing input produces an error. If a checksum fails, inspect the named cache entry before removing it, then rebuild online. You can also use a clean absolute `BLOODOS_TOOLCHAIN` directory.

For a local archive, run `scripts/package-linux` after the release build. It selects only runtime files and notices. This keeps private diagnostics and the offline provider in `out/test-only/` out of the bundle. See the [runtime and redistribution notes](toolchain-packaging.md) before moving it to another machine.

`scripts/run --doctor` checks the local Git, Node and Python WebKit dependencies and renders a temporary offscreen frame. It never connects to a checkout, signs in to Codex or sends a prompt. It reports whether a display is configured. Test the actual WebView and controls separately on X11.

The launcher preserves the working directory. When `DISPLAY` is set, it selects X11 for the shell and embedded WebKit windows, including on desktops that also expose `WAYLAND_DISPLAY`. If only `WAYLAND_DISPLAY` is available, the launcher warns about unavailable features. Browser requests fail without launching a helper and screenshots cannot be saved from the visible window. Enable Xwayland in the desktop session and relaunch with `scripts/run` to use these features. To test the native Wayland shell deliberately, run `env -u DISPLAY scripts/run --workspace "$PWD"` from a Wayland session.

For compiler-only work, `scripts/setup-linux` prepares the user cache and `scripts/blood` runs the pinned compiler. After the first full build these commands run focused tests and rebuild only the desktop

```sh
scripts/blood test -k 'agent control'
scripts/blood test -k 'device services'
scripts/blood build desktop --dev -o out/bloodos
```

Direct compiler builds also search the development cache for WebGPU, so standalone test executables work. Use `scripts/build` for a relocatable bundle. The setup script installs a private Clang driver with an include tree for WebGPU and replaces Blood UI's Linux inline-assembly library declarations with equivalent Clang pragmas at compile time. The upstream sources and package lock remain intact.

## Clean checkout and release checks

The [Linux workflow](../.github/workflows/linux.yml) builds on a fresh Ubuntu 26.04 runner with read-only repository access. It uses a disposable host, provider fixture and WebKit pages. It publishes no archive. Install the extra Ubuntu test packages to run the same checks locally.

```sh
sudo apt install xvfb xauth dbus-daemon openbox xdotool x11-utils xclip python3-pil desktop-file-utils libgtk-3-bin librsvg2-common
```

With a release build in place, run these checks from the repository root.

```sh
scripts/blood check --all-errors
scripts/blood lint
scripts/blood test --all-errors
node host/test/run.mjs
xvfb-run -a dbus-run-session -- /usr/bin/python3 -I -B browser/test_webview.py
/usr/bin/python3 -I browser/test_desktop.py out/bloodos
scripts/test-desktop
scripts/test-desktop --browser-lifecycle
scripts/test-desktop --chat-stream
scripts/test-desktop --search
scripts/test-desktop --organization
scripts/test-agent
scripts/test-recovery
scripts/test-distribution
scripts/test-installation
```

The desktop harness creates its own X11 display and uses Mesa lavapipe. See [Browser lifecycle](performance.md#browser-lifecycle) for longer WebKit runs and how to interpret the resource samples. Recovery tests also use the C compiler. The distribution check rejects simulated bad downloads, corrupted fonts and dependency changes, then unpacks the private archive into a path containing spaces, verifies its checksums and runs the packaged diagnostics. The installation test uses private home, XDG and display directories to launch the menu entry, upgrade the app and check conservative uninstall behavior.

## Rendering and device checks

```sh
scripts/run --headless-render /tmp/bloodos.png --width 1200 --height 780
xvfb-run -a dbus-run-session -- scripts/run --workspace "$PWD"
```

The second command requires Xvfb, xauth and dbus-run-session. To force a CPU Vulkan renderer, set `VK_DRIVER_FILES` to your installed Mesa lavapipe ICD JSON, for example `/usr/share/vulkan/icd.d/lvp_icd.json`. A headless render exercises native drawing only. Use a visible X11 session for the clipboard, WebKit and the user-triggered window screenshot. Capture requires a new writable filename, uses mode 0600 and targets only the named BloodOS window. Keep the window visible and unobscured. X11 can return incomplete pixels for hidden or obscured content.

## Control boundaries

Only grant Browser control on trusted pages. The broker allows one in-flight request per desktop and grants access per chat run, workspace and target. An expired or cancelled request is discarded. A remote loopback URL requires an explicit matching SSH forward. The prompt shows both the remote service and mapped device origin. A forward disconnect invalidates access. The origin check covers top-level navigation. Subresources still use WebKit networking, and page labels cannot reliably describe every sensitive operation. Keep purchases, publishing, deletion and sign-in under human control.

## Idle behavior

Blood 0.0.20 implements Linux `blood_ui_watch_fd` as an unsupported operation. Registering an FD through `ui.app.Shell.fd` therefore produces fallback readiness messages every turn, even for an idle socket. Unconditionally invalidating and waking in response caused continuous rendering under lavapipe.

The desktop lets X11 wake the runner for input. On each turn it checks the host and Browser sockets with nonblocking `poll`, including hangup. The runner caps its idle wait at 100 ms and temporarily reduces the cap to 8 ms during bursts of traffic. Expiring the wait alone does not invalidate a frame. To check for regressions, sample the desktop PID after the first frame settles, after detaching a terminal, and after closing Browser. Include a PTY echo and first WebKit load to check responsiveness. The renderer, workspace service and WebKit processes have separate CPU costs.

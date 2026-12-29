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

The local server build uses revision `33d56af1064ed472284f7f4a0ea2c297e6d8714f` of the BloodCode fork. Put that checkout at `../bloodcode` or set `BLOODCODE_SRC` to its absolute path. The build extracts the pinned tree and applies the Codex integration patch in a temporary directory. It leaves the checkout unchanged.

## Build and launch

From the repository root run

```sh
scripts/build
scripts/run --workspace "$PWD"
```

The default build uses `--dev` for both executables. Use `scripts/build --release` for an optimized desktop and workspace server. The server cache distinguishes build profiles and bundled library paths. On success, `out/build-mode` records the selected flag. The bundle includes the font licenses in `out/fonts/` and the Blood, OpenCode and wgpu-native notices in `out/licenses/`.

The first build downloads Blood 0.0.20, wgpu-native 29.0.1.1, Inter, IBM Plex Mono and their font licenses into `${XDG_CACHE_HOME:-$HOME/.cache}/bloodos`. Set `BLOODOS_TOOLCHAIN` to an absolute directory to override that location. Downloads are SHA-256 checked. The package manager separately fetches the locked Blood packages. Set `BLOOD_PKG_OFFICIAL_REPO` to a local Blood Git mirror with tag `v0.0.20` if needed.

The setup step uses Python 3 and a checksum-pinned FontTools 4.61.1 wheel to generate static Inter weights 440 and 530. The wheel runs from the temporary build directory and leaves the system Python installation unchanged.

Copy the entire `out/` directory together. The executable finds the bundled WebGPU library through its own directory. Running a built bundle needs the system runtime dependencies and Node. The source checkout and compiler cache can stay on the build machine.

The launcher preserves the working directory. When `DISPLAY` is set, it selects X11 for the shell and embedded WebKit windows, including on desktops that also expose `WAYLAND_DISPLAY`. If only `WAYLAND_DISPLAY` is available, the launcher warns about unavailable features. Browser requests fail without launching a helper and screenshots cannot be saved from the visible window. Enable Xwayland in the desktop session and relaunch with `scripts/run` to use these features. To test the native Wayland shell deliberately, run `env -u DISPLAY scripts/run --workspace "$PWD"` from a Wayland session.

For compiler-only work, `scripts/setup-linux` prepares the user cache and `scripts/blood` runs the pinned compiler. After the first full build these commands run focused tests and rebuild only the desktop

```sh
scripts/blood test -k 'agent control'
scripts/blood test -k 'device services'
scripts/blood build desktop --dev -o out/bloodos
```

Direct compiler builds also search the development cache for WebGPU, so standalone test executables work. Use `scripts/build` for a relocatable bundle. The setup script installs a private Clang driver with an include tree for WebGPU and replaces Blood UI's Linux inline-assembly library declarations with equivalent Clang pragmas at compile time. The upstream sources and package lock remain intact.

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

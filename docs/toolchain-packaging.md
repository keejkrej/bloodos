# BloodOS Linux preview bundle

This archive is for local testing. Keep it private. The pinned BloodCode source tree has no license file, and the bundle has not undergone a redistribution review.

## Runtime

Use x86-64 Linux with a compatible glibc, X11 or Xwayland, a session bus and a Vulkan driver. Install Git, Node 22.4+ with WebSocket support on `PATH`, and the usual shell tools. For live chats, install and sign in to Codex on the machine hosting the checkout. The editor and terminal can run without a provider.

For example, these Ubuntu 26.04 packages supply the native libraries, software Vulkan driver and WebView.

```sh
sudo apt install git libsqlite3-0 libxcb1 libxcb-randr0 libpng16-16t64 \
  libwayland-client0 libxkbcommon0 libharfbuzz0b libfontconfig1 libfreetype6 \
  libvulkan1 mesa-vulkan-drivers fonts-dejavu-core \
  python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
```

Check Node separately with `node --version`. Browser uses WebKitGTK 4.1 through GTK 3 and Python GI in `/usr/bin/python3`. Leave the WebKit sandbox enabled. Use HTTPS for sites and HTTP only for loopback previews.

## Launch from the archive

Extract in a fresh directory, keep the files together and substitute the absolute path of a trusted project.

```sh
tar -xzf bloodos-linux-x86_64.tar.gz
cd bloodos-linux-x86_64
sha256sum -c SHA256SUMS
./launch --workspace /absolute/path/to/checkout
```

The launcher selects X11 when `DISPLAY` is set and preserves the working directory. You can also invoke it by absolute path from a checkout. The compiled desktop and host need no compiler, build cache or source tree. The checksums detect damaged files. They do not authenticate the archive.

Press `Ctrl+Shift+T` for a terminal, `Ctrl+O` to open a file and `Ctrl+Shift+P` for commands. Save edits before quitting. Chat history and terminal processes belong to a separate host service for that checkout. Its default state directory is under `~/.local/state/bloodos/workspaces/`. A terminal runs as your account. Only grant Browser control on trusted pages.

## Components and notices

- The patched BloodCode host comes from the Blood rewrite of the [BloodCode fork](https://github.com/keejkrej/bloodcode). See `host/revision` for the exact commit.
- Blood 0.0.20 and its packages come from [Anomaly](https://github.com/anomalyco/blood/tree/v0.0.20). See `licenses/blood/` for the MIT license, Unicode license and third-party notices.
- The shell adapts controls and colors from [OpenCode desktop](https://github.com/anomalyco/opencode/tree/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop). Its MIT license is in `licenses/OpenCode.txt`.
- [wgpu-native 29.0.1.1](https://github.com/gfx-rs/wgpu-native/tree/v29.0.1.1) is included under the MIT license in `licenses/wgpu-native/LICENSE.MIT`.
- The bundle includes Inter, its generated static weights 440 and 530, and IBM Plex Mono. See `fonts/inter-OFL.txt` and `fonts/ibmplexmono-OFL.txt` for their SIL Open Font Licenses.

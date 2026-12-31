# BloodOS Linux preview bundle

This archive is for local testing. Keep it private. The MIT license covers original BloodOS contributions. The pinned BloodCode source tree has no general license file, and the bundle has not undergone a redistribution review. See `NOTICE.md` for component attribution.

## Runtime

Use x86-64 Linux with a compatible glibc, X11 or Xwayland, a session bus and a Vulkan driver. Install Git, Node 22.4+ with WebSocket support on `PATH`, and the usual shell tools. For live chats, install and sign in to Codex on the machine hosting the checkout. The editor and terminal can run without a provider.

For example, these Ubuntu 26.04 packages supply the native libraries, software Vulkan driver and WebView.

```sh
sudo apt install git libsqlite3-0 libxcb1 libxcb-randr0 libpng16-16t64 \
  libwayland-client0 libxkbcommon0 libharfbuzz0b libfontconfig1 libfreetype6 \
  libvulkan1 mesa-vulkan-drivers fonts-dejavu-core \
  python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 librsvg2-common
```

Check Node separately with `node --version`. Browser uses WebKitGTK 4.1 through GTK 3 and Python GI in `/usr/bin/python3`. Leave the WebKit sandbox enabled. Use HTTPS for sites and HTTP only for loopback previews.

## Install for your account

For the optional application menu entry, use the BloodOS source checkout. Choose a trusted local project and substitute its absolute path for the example below. Run the commands as your normal user.

```sh
scripts/build --release
scripts/package-linux
scripts/install-linux --workspace "/absolute/path/to/checkout"
```

Open **BloodOS** from the application menu. Its launcher remembers the checkout and the Node executable selected at installation. The installed files work independently of the source tree. You can also use the command line.

```sh
"$HOME/.local/bin/bloodos" --doctor
"$HOME/.local/bin/bloodos" --workspace "/another/checkout"
```

The override applies to one launch. Pass the checkout as a separate argument after `--workspace`. If `~/.local/bin` is on your `PATH`, the shorter `bloodos` command works. Rerun the install command to change the menu's default project or record a new Node path.

The installer compares the archive byte for byte with the local release, checks its manifest and stages a private copy under `${XDG_DATA_HOME:-$HOME/.local/share}/io.github.keejkrej.BloodOS`. To install a relocated copy of the same archive, add `--archive /path/to/bloodos-linux-x86_64.tar.gz`. The app uses a private settings file for the two paths. The CLI, menu entry and icon are links to managed files. The installer does not change shell startup files.

### Upgrade or roll back

Save important edits and choose **Quit BloodOS** in each running instance. The current installer refuses to replace or remove a running desktop. Older installers may lack this check. Linux must support atomic directory exchange on the chosen filesystem.

Keep the previous trusted source tree with its release build and archive in `out/`. Build and package the new revision in a separate directory, then run its install command with the same account, XDG settings and desired checkout. The installer refuses a damaged archive or an unrelated app or launcher.

To roll back, quit again. Run this command in the previous source tree with the original checkout path.

```sh
scripts/install-linux --workspace "/absolute/path/to/checkout"
```

Each installer checks the archive against its own local build. Keeping the archive alone is insufficient. Reinstalling changes the application and its launch settings. It leaves project files, host history and recovery data at their current versions. Verify checkpoint compatibility before relying on an older client to restore drafts.

### Remove the app

To remove an unchanged installation, quit the desktop and use the same account and XDG settings. Run this command in the source checkout.

```sh
scripts/uninstall-linux
```

Removal leaves checkouts, recovery files and host services intact. If you have added files to the installation or changed its links, removal stops so you can inspect them first. If a change arrives during the final directory swap, the installer preserves the old directory and prints its path.

During removal or cleanup after a failed first install, the installer moves each launcher link into a private `.bloodos-link-*` directory beside it. It deletes the link only if its target text exactly matches the installed path. If it finds an unexpected entry, it tries to put it back without overwriting anything. If that fails, it prints the preserved entry's path.

An interruption can leave an entry in the private directory. Once the installer has stopped, inspect both locations and save any files you need elsewhere before retrying.

## Launch from the archive

Extract in a fresh directory, keep the files together and substitute the absolute path of a trusted project.

```sh
tar -xzf bloodos-linux-x86_64.tar.gz
cd bloodos-linux-x86_64
sha256sum -c SHA256SUMS
./launch --doctor
./launch --workspace /absolute/path/to/checkout
```

`./launch --doctor` verifies the archive manifest, checks local dependencies and renders an offscreen frame in a temporary folder. It does not open a project or contact an agent provider. Running a live Browser session still needs a working display, session bus and WebKit sandbox.

The launcher selects X11 when `DISPLAY` is set and preserves the working directory. You can also invoke it by absolute path from a checkout. The compiled desktop and host need no compiler, build cache or source tree. The checksums detect damaged files. They do not authenticate the archive.

Press `Ctrl+Shift+T` for a terminal, `Ctrl+O` to open a file and `Ctrl+Shift+P` for commands. Save edits before quitting. Chat history and terminal processes belong to a separate host service for that checkout. Its default state directory is under `~/.local/state/bloodos/workspaces/`. A terminal runs as your account. Only grant Browser control on trusted pages.

The desktop keeps recovery checkpoints under `${XDG_STATE_HOME:-$HOME/.local/state}/bloodos/device/` by default. These owner-only files are plain text. They can contain unsent chat drafts, unsaved edits and checkout paths. Browser URLs and device permission grants do not survive restart. Use `./launch --fresh --workspace /absolute/path/to/checkout` to skip reading and writing these local checkpoints for one launch. This flag leaves host-side history and services intact.

## Components and notices

- Original BloodOS contributions use the MIT license in `LICENSE`.
- The patched BloodCode host comes from the Blood rewrite of the [BloodCode fork](https://github.com/keejkrej/bloodcode). See `host/revision` for the exact commit. The T3 Code-derived portions have an MIT notice in `licenses/T3Code.txt`.
- Blood 0.0.20 and its packages come from [Anomaly](https://github.com/anomalyco/blood/tree/v0.0.20). See `licenses/blood/` for the MIT license, Unicode license and third-party notices.
- The shell adapts controls and colors from [OpenCode desktop](https://github.com/anomalyco/opencode/tree/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop). Its MIT license is in `licenses/OpenCode.txt`.
- [wgpu-native 29.0.1.1](https://github.com/gfx-rs/wgpu-native/tree/v29.0.1.1) is included under the MIT license in `licenses/wgpu-native/LICENSE.MIT`.
- The bundle includes Inter, its generated static weights 440 and 530, and IBM Plex Mono. See `fonts/inter-OFL.txt` and `fonts/ibmplexmono-OFL.txt` for their SIL Open Font Licenses.

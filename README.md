# BloodOS

BloodOS is a native development desktop built in [Blood](https://github.com/anomalyco/blood). Every chat, file, terminal and web page gets its own tab in the sidebar. Drag a tab into a new window, tile two apps together or give one the whole screen. An agent can test a page in the background while you keep typing in your editor.

**Linux developer preview** · [Build requirements](docs/toolchain.md#prerequisites) · [Keyboard shortcuts](#keyboard-shortcuts) · [Release roadmap](docs/roadmap.md)

![BloodOS showing the editor tiled beside a live contacts preview, with a chat and terminal in the sidebar](docs/assets/desktop.png)

*A demo project with a manual split. Opening the preview leaves the layout alone until you choose **Tile right**.*

## Try it locally

Use x86-64 Linux with X11 or Xwayland, a session bus and Vulkan. Install the [native prerequisites](docs/toolchain.md#prerequisites), including Clang and LLD 21, Node 22.4+ with WebSocket support and WebKitGTK 4.1. The first build fetches the pinned toolchain, BloodCode sources and fonts. A separate BloodCode checkout is optional.

```sh
git clone https://github.com/keejkrej/bloodos.git
cd bloodos
scripts/build --release
scripts/run --doctor
scripts/run --workspace "$PWD"
```

`--doctor` checks dependencies, loads the host relay modules and renders an offscreen frame without starting a service. The last command opens this checkout. To work elsewhere, substitute an absolute project path for `"$PWD"`.

### A first session without a provider

1. Press `Ctrl+Shift+F` and search for `PREVIEW_LIMIT`. Select a match in [preview.mjs](tests/fixture/preview.mjs) to open the editor at that line.
2. Open a terminal with `Ctrl+Shift+T` and run `node tests/fixture/check.mjs`. Both CSV checks should pass. Choose **Tile right** from the file's row menu to see the editor beside the terminal.
3. Select the file, press `Ctrl+N` and type a chat draft. Press `Ctrl+T` and enter an HTTPS address or an HTTP loopback URL. The page fills the work area. Switch back to see your draft.
4. Drag the terminal tab outside the window. Press `Ctrl+Shift+P` and choose **New workspace**. Press `Ctrl+Shift+K` and search for the terminal to return to its window.

A **workspace** is a desktop with its own windows. The `--workspace` flag selects the **checkout** shared by all desktops in that launch. Open another worktree in a separate launch.

### Install for your account

After the release build, quit BloodOS and run these commands from the source checkout as your normal user.

```sh
scripts/package-linux
scripts/install-linux --workspace "$PWD"
```

Open **BloodOS** from the application menu or run `~/.local/bin/bloodos`. The installer remembers your local checkout. Quit all installed desktops before updating or removing the app. Keep the previous source tree, release build and matching archive for [rollback](docs/toolchain-packaging.md#upgrade-or-roll-back). Run `scripts/uninstall-linux` under the same account to remove the app. It checks for modified files and preserves checkouts, recovery data and host services.

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Command palette · Switch session across workspaces | `Ctrl+Shift+P` · `Ctrl+Shift+K` |
| Next or previous tab in this window | `Ctrl+Tab` · `Ctrl+Shift+Tab` |
| Next or previous visible region | `F6` · `Shift+F6` |
| New chat · Line break | `Ctrl+N` · `Shift+Enter` |
| Open file · Search saved files · Find in the editor · Save | `Ctrl+O` · `Ctrl+Shift+F` · `Ctrl+F` · `Ctrl+S` |
| New terminal · New web tab | `Ctrl+Shift+T` · `Ctrl+T` |
| Browser address · Back or forward · Reload | `Ctrl+L` · `Alt+Left` or `Alt+Right` · `Ctrl+R` |
| Toggle sidebar · Full screen | `Ctrl+Shift+B` · `F11` |
| Close session · Close native window | `Ctrl+W` · `Ctrl+Q` or `Ctrl+Shift+Q` |

With a sidebar row focused, use the arrows to move, `Enter` to select, `F2` to rename, `Ctrl+Shift+Up` or `Ctrl+Shift+Down` to reorder and `Shift+F10` for its menu. **Group by app** limits reordering to that app. [Session aliases and workspace names](docs/design.md#sidebar-grouping) stay local.

In chat, `Ctrl+X` leaves the draft and clipboard unchanged if the selection exceeds 1 MiB of UTF-8 text. Cut smaller sections instead. If the draft already exceeds 1 MiB, `Ctrl+Z` cannot restore it after a cut. Check the caret position before pasting. `Ctrl+V` inserts the current clipboard contents there.

In BloodEdit, `Ctrl+X` removes the selection only after the clipboard accepts it. If the clipboard rejects the write or the selection exceeds 1 MiB of UTF-8 text, BloodEdit warns you and leaves the text in place. In a truncated preview, `Ctrl+X` only copies. If another app cannot paste a cut, press `Ctrl+Z` in BloodEdit to undo it.

Each BloodEdit tab keeps up to 64 changes for Undo and Redo. Removed and inserted UTF-8 text count together toward a 2 MiB limit. Replacing one 1 MiB draft with another leaves room to undo only that change. Restarting clears history.

If a single edit would exceed 2 MiB, BloodEdit warns you and keeps the draft and selection intact. Select less text and edit in smaller steps. Each cut or paste has a separate 1 MiB limit. You can edit larger drafts locally, but the host only saves files up to 1 MiB.

Terminal handles many shortcuts itself. Use the command palette for desktop actions. Closing a terminal tab detaches its view. **Reopen a session** restores it while the shell is running. **End terminal process** stops the shell. To exit all workspaces, choose **Quit BloodOS** in the palette or workspace menu.

## Work with an agent

In chat, choose **View changes**. Select a file heading to open its BloodEdit tab or return to your existing selection. Select a numbered `+` line to highlight the whole line, including spaces but excluding the line ending. If the text at that line number has changed, BloodEdit warns you and keeps your draft, selection and Find state intact. Neither action edits the file, creates a split or grants agent access.

With the chat composer focused, use `Page Up` or `Page Down` to scroll the diff. Move between controls with `Tab` or `Shift+Tab`. Check that the link you want is highlighted before pressing `Enter`.

If **Approval required** appears above the diff, choose **Review request** to return to the conversation. **Allow once** and **Deny** appear only there and require write access.

Install and sign in to Codex on the [workspace host](host/README.md#local-and-remote-use). A chat can request a new Browser tab or [ask you to share an existing page](docs/browser.md#share-a-page-you-already-opened). Check the requesting run and origin before granting read or control. Sharing an existing page ends when its document changes, even on reload. Choose **Agent access** in the palette to pause, resume or revoke Browser and editor Find permissions from any app.

Use a trusted checkout. Terminal runs with the host account's privileges. WebKit loads pages on your device. Grant control only on trusted previews and take over for sign-in or sensitive actions.

## Recovery and privacy

BloodOS keeps **plain-text, owner-only checkpoints** in `${XDG_STATE_HOME:-$HOME/.local/state}/bloodos/device/`. They can contain checkout paths, names, layouts, unsent prompts and unsaved edits, including drafts for remote projects. Save important work explicitly. A crash can lose recent keystrokes.

- Reopen the same checkout to restore the last checkpoint. For remote work, use the same SSH alias. Two aliases for the same canonical checkout share [host chat history](host/README.md#state-and-trust) but keep separate drafts and window layouts on this device.
- Use `Ctrl+Shift+K` to return to sessions in other windows and hidden workspaces. Browser tabs start blank. Web profiles, navigation history and agent permissions stay out of checkpoints.
- **Quit BloodOS** brings each unsaved file forward, including files in hidden workspaces. Check the workspace and file path before choosing **Save** or **Discard**. **Cancel** stops quitting and keeps the current draft. Earlier saves and discards still apply.
- If the final checkpoint fails, choose **Cancel** to stay open or fix the storage issue and choose **Retry** to save local recovery data and quit. **Quit anyway** can lose recent changes or bring back older drafts on restart.
- Run `scripts/run --fresh --workspace "$PWD"` to skip reading and writing checkpoints for one launch. Existing checkpoints, host chat history and running terminals remain in place.
- Use `BLOODOS_READ_ONLY=1 scripts/run --workspace "$PWD"` to inspect files and chats. You can draft locally. This connection cannot save, send prompts, approve actions or use terminals. Add `--fresh` to skip local recovery as well.

If the quit dialog says **Recovery file changed**, choose **Cancel** and copy your drafts somewhere private. Check whether another BloodOS desktop is using the same checkout. Never delete or replace a live `.lock` file to force a save.

If the recovery directory or lock moved or was replaced, **Retry** can save only once the original is back in place. If another checkpoint appeared during the first save, BloodOS leaves it intact. Move it somewhere private before retrying.

For an existing checkpoint, BloodOS checks the file's identity, size, modification time and contents again. If the original was moved aside, preserve the replacement and move the original back unchanged. A copy has a different file identity. Avoid editing recovery data while BloodOS is running. Changes during a save can still be lost.

## Use a devbox

Follow the [host setup](host/README.md#local-and-remote-use) to install a matching host and configure key-based SSH with a verified host key. Use your SSH alias and the checkout path **on the devbox**.

```sh
BLOODOS_SSH=devbox scripts/run --workspace /srv/src/project
```

SSH carries [operations and events](docs/spec.md#what-crosses-the-network), including requested file contents and terminal output. To preview a devbox service, add `BLOODOS_FORWARD_PORT=3000` at launch and open `http://localhost:3000` in BloodOS. A lost or replaced forward clears that preview. Reopen it after reconnecting.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| Browser or screenshots unavailable | Run `scripts/run --doctor`. Check `DISPLAY`, X11 or Xwayland and the session bus. Keep the WebKit sandbox enabled. |
| Offline | Check the workspace menu for the error. [Verify the host](host/README.md#reconnect-after-a-failure), then choose **Reconnect workspace**. Check earlier commands before retrying. |
| Changed on disk | Compare **View disk** and **View draft**. **Keep draft** lets your next save replace the disk version you reviewed. |
| Recovery off or failed | Choose **Local recovery details**. Check disk space, directory permissions and other instances. The first save requires a filesystem that supports Linux `RENAME_NOREPLACE`. An invalid checkpoint stays untouched. |

## Development

See the [build and offline cache guide](docs/toolchain.md#build-and-launch) and [Linux test prerequisites](docs/toolchain.md#clean-checkout-and-release-checks). Desktop tests use a private X11 display and an offline provider fixture.

<details>
<summary>Verification commands</summary>

| Command | Coverage |
| --- | --- |
| `scripts/blood test --all-errors` | Native app and integration logic |
| `node host/test/run.mjs` | [Host operations and permissions](host/README.md#build-and-check) |
| `scripts/test-desktop` | Tiling, window moves, clipboard, WebKit and screenshots |
| `scripts/test-desktop --chat-stream` | Chat recovery, streamed replies, approvals and diff navigation |
| `scripts/test-desktop --organization` | Tab names, ordering, focus, switching and restart |
| `scripts/test-desktop --search` | File lookup, literal text search and jumping within drafts |
| `scripts/test-desktop --ssh` | Optional [loopback OpenSSH test](host/README.md#build-and-check) on one machine |
| `scripts/test-agent` | Editor Find and Browser handoff |
| `scripts/test-recovery` | Private storage, crash recovery across windows and workspaces, read-only access, reconnect and conflicts. Requires `cc`. |
| `scripts/test-distribution` | Input integrity and a relocated release build |
| `scripts/test-installation` | Application menu, draft and layout recovery through reinstall and removal. See [testing two builds](docs/roadmap.md#c-qualify-a-public-linux-release). |
| `scripts/test-desktop --startup` | [Ten launches](docs/performance.md#launch) into one saved chat on a running host |
| `scripts/test-desktop --stress` | [Input latency and resource use](docs/performance.md#typing-and-idle-cost) with 3 and 63 sessions |

</details>

The [product specification](docs/spec.md), [design guide](docs/design.md) and [release checks](docs/mvp.md#release-checks) describe the target experience. The native editor is provisional. Full BloodEdit integration, native Wayland embedding, macOS and Windows remain [future work](docs/roadmap.md).

## License and distribution

Original BloodOS contributions use the [MIT license](LICENSE). See [third-party notices](NOTICE.md) for bundled components. Keep the [preview archive](docs/toolchain-packaging.md) private pending redistribution review of the pinned BloodCode host.

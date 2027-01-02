# BloodOS release roadmap

The first production target is a full day of development on x86-64 Linux. Start in a local checkout, connect to a devbox, let an agent test a preview while you edit, then close the desktop and pick up the work again.

The [developer preview](../README.md) includes the recovery and navigation features below, plus a local installer. Its automated desktop tests use a private X11 display, synthetic projects and an offline provider. The next step is to repeat the workflow with a real provider, a second machine and a physical display. Public binary distribution remains on hold.

The [loopback OpenSSH test](../host/README.md#build-and-check) passed on one Linux machine with separate client and host directories. It covered remote search, chat recovery, a forwarded WebKit preview and revocation when the connection dropped. The page stayed disconnected until explicitly reopened. Run `scripts/test-desktop --ssh` to repeat it.

## A. Recover work after an interruption

The preview includes [device checkpoints](../README.md#recovery-and-privacy), read-only connections and [host reconciliation](../host/README.md#reconnect-after-a-failure). Run [the recovery suite](../scripts/test-recovery) with the offline provider for local coverage. It simulates a dropped relay. Repeat these checks in a disposable checkout on a real devbox before release.

After a forced stop on X11, the [restart test](../tests/recovery.py) recovered three windows across two workspaces. The tiled editor regained keyboard focus and its text selection. Both chat drafts survived, one in a detached window and one in the hidden workspace. Quitting from the detached window brought the unsaved file forward. Canceling preserved the edit without writing it to disk.

The same suite quit with two files named `notes.txt` in different workspaces. Each prompt showed the workspace and relative path, even on a renamed tab at 420 × 320. Closing the window left the prompt open. Saving the first file and canceling the second kept the second draft. After **Discard** and a failed checkpoint, **Retry** preserved the first save without repeating it. The discarded draft stayed gone after restart. In read-only mode, **Save** stayed disabled in its usual position and clicking it left the draft intact.

On private X11, the [recovery test](../tests/recovery.py) delayed a successful save reply during tab close and **Quit BloodOS**. The test typed a character and undid the edit before the reply arrived. Build `e41a90ca` closed the tab or quit. Build `478c14df` marked the file saved and kept the tab open in both cases. Redo restored the edit, and a fresh **Save** completed each action. [Native tests](../desktop/src/recovery_tests.blood) also verified that editing another file during the save cancels Quit.

The [checkpoint tests](../desktop/src/recovery_tests.blood) distinguish missing tab lists and draft fields from intentional empty values. A saved editor can have an empty draft because the user deleted all its text. Each V1 tab must include the `dirty` flag, and only editors with unsaved edits carry a base revision. Existing V1 checkpoints already use this format.

On private X11, removing `dirty` from an intentionally emptied editor's checkpoint made build `66989e54` reload the disk text and replace the checkpoint on Quit. The [restart test](../tests/recovery.py) now checks that BloodOS opens a blank workspace and leaves both the damaged checkpoint and the file untouched after Quit.

BloodOS creates the first [device checkpoint](../desktop/src/device/recovery.c) atomically with Linux `renameat2` and `RENAME_NOREPLACE`. The [native tests](../desktop/test_recovery_store.py) put another file in place just before the rename. BloodOS reported a conflict, preserved that file and saved successfully after its removal. When the tests simulated an unsupported filesystem, the save returned a storage error and left no checkpoint or temporary file.

Before replacing an existing checkpoint, BloodOS compares the device, inode, size, modification time and [exact bytes](performance.md#checkpoint-writes) with the last version it read or saved. A missing file or detected change blocks the write, including on **Retry**.

BloodOS verifies the recovery directory and workspace lock before staging a checkpoint and again before renaming it. In native tests, moving or replacing the directory, substituting a separately held lock and removing the lock during staging each blocked the save. Another program can still change the directory, lock or existing checkpoint between the final check and rename.

In separate runs, the restart test swapped in another checkout's checkpoint, edited a draft in place while preserving the inode, size and exact modification time, and replaced the recovery directory. Each time, autosave and Quit left the external changes intact. **Cancel** kept the unsent draft available. Once the test restored the original file or directory, **Retry** saved the draft. In the directory test, the draft survived restart and the replacement checkpoint stayed untouched.

Two SSH aliases for the same loopback checkout opened the same host chat. Each alias restored its own unsent draft and layout after restart. One used a split and the other a single pane. Neither launch changed the other alias's checkpoint. Repeat this check on a real devbox.

The loopback SSH test withheld two successful save replies. Reconnecting preserved later edits in the first case and kept both versions for review after a competing write in the second. Neither save was replayed.

The test also withheld the acknowledgements for a new chat's first prompt and the user's **Deny** decision. Both reconnects restored the same thread and preserved the draft. The first showed the pending approval and the second showed the completed turn. The relay and offline provider each recorded one prompt and one decision for this turn.

With the acknowledgement for the terminal's Return key withheld, the command finished while SSH was down. The desktop reattached to the same shell PID, displayed the offline output and accepted a second command. Neither the original command nor keystrokes typed offline were replayed. A shell that exited during another disconnect stayed stopped.

In the [host test](../host/test/run.mjs), two clients answered a cursor position query from the same PTY. The shell received one generated answer and ordinary input from both clients, including pasted bytes identical to the answer. After the first responder detached, the remaining client answered the next query.

The [loopback test](../host/test/ssh.py) interrupted one terminal subscription while SSH stayed connected. **Retry** reattached to the same shell PID and restored the display. The shell received no keystrokes typed during the interruption or between the attach acknowledgement and the fresh snapshot. Repeat this [recovery check](../host/README.md#reconnect-after-a-failure) on a real devbox with another session active.

The same desktop reconnected read-only, then regained write access. An active Browser grant ended at disconnect and the forwarded preview stayed unloaded until explicitly reopened. In a second access change, editor and chat drafts survived both reconnects. The desktop blocked saves, prompts, approval decisions, terminal typing and paste before they reached the read-only relay. Restoring write access reattached the existing shell without replaying blocked actions.

| Outcome | Acceptance check |
| --- | --- |
| Recover the last device checkpoint | Put a chat draft in a detached window and select text in an unsaved file in a split. Leave a second workspace hidden. Kill the client and reopen the same checkout. Before clicking, check keyboard focus and the selection. Verify session IDs, layout and drafts in both workspaces. Repeat with another host, a second launch and a damaged checkpoint. Keep recovery data private to the device and isolate each host and checkout. |
| Quit deliberately | Edit two files with the same name in different directories and workspaces. Rename one tab. Choose **Quit BloodOS** and check each prompt identifies its file and workspace. Try closing the window while prompted. Save the first file, cancel the second and verify both files and the remaining draft. Quit again and discard the second edit. Block the final checkpoint and verify Cancel keeps BloodOS open. Restore local storage and use Retry. Reopen the checkout and confirm the discarded edit stays gone. Repeat with a cleared chat draft and check that Quit anyway leaves the previous checkpoint intact. |
| Reconnect safely | Drop SSH during a prompt, approval, terminal command and save. Verify each effect occurs at most once. Reattach to the surviving shell and thread. A stopped shell stays stopped. Repeat the lost save reply checks on a real devbox with newer local edits and a competing writer. |
| Respect effective access | Reconnect to the same devbox read-only, then restore write access. Verify the host, checkout and access level each time. Keep editor and chat drafts local. Block saves, prompts, approvals and terminal input at both ends while read-only. Check that blocked actions never replay, agent grants stay revoked and forwarded previews require explicit reopening. |
| Build from a fresh clone | Run [Linux CI](../.github/workflows/linux.yml) with an empty cache, no sibling checkout and no provider credentials. Build the pinned sources, run the [offline checks](../README.md#development) and reject a damaged download. |
| Keep typing responsive | Repeat the [sidebar measurements](performance.md#typing-and-idle-cost) on a physical display. Record the refresh rate, compare visible echo with scene costs and check focus, selection and tear-off after changing layouts. |

## B. Work across apps without losing focus

[BloodEdit](../desktop/src/editor/input.blood) checks the active session, document revision and selection before cutting. A rejected clipboard write or a selection over the 1 MiB paste limit leaves the text intact. On private X11 the [desktop test](../tests/desktop.py) read the cut line with `xclip` and verified that one Undo restored the text and cleared the modified indicator. Clipboard acceptance cannot guarantee delivery to another app.

On private X11, replacing 524,288 bytes with 524,289 bytes in BloodEdit cleared Undo in build `d165cfb7`. The [desktop test](../tests/desktop.py) now verifies both drafts byte for byte through Undo and Redo, then undoes both edits to restore the clean original. The file on disk stays unchanged.

[Native tests](../desktop/src/editor/buffer_tests.blood) verified Undo and Redo after replacing one 1 MiB draft with another. When the two texts exceeded 2 MiB by one byte, BloodEdit refused the edit and preserved the selection and prior Undo and Redo history. Older changes can still expire, and checkpoints omit history.

On private X11, build `9448fe54` passed eight BloodEdit [clipboard sequences](../desktop/src/clipboard.blood) with and without a pause between shortcuts. After Ctrl+V, Ctrl+A selected the updated draft, Ctrl+S saved the pasted text and Ctrl+W prompted before closing. Both detached editors kept their own drafts. Arrow and deletion keys at either end of empty and edited files no longer crashed the desktop.

Editing a draft dismisses BloodEdit’s [Reload prompt](../tests/recovery.py). On private X11, typing, pasting, undoing or pressing Backspace was followed by a click at the original **Discard** position, with and without a pause. Build `c6379ef1` lost the updated draft in all eight cases. Build `e41a90ca` preserved all eight drafts in the editor and checkpoint and left the file untouched. Choosing **Discard** in a fresh prompt loaded the latest changes from disk.

Terminal binds each paste to its original window, session and stream. [Losing the stream](../desktop/src/transport_tests.blood) discards pending input without replay. In five local checks the terminal test reader received plain text before a queued Return.

Twelve confirmation checks covered local multiline text, local tabs and plain text over simulated SSH. The reader received no bytes before approval or when canceling with a queued Escape, Return on the focused **Cancel** button or a click on **Cancel**. After the clipboard changed, clicking **Paste** sent only the original text and discarded the queued Return. The next keystrokes arrived exactly once without refocusing the terminal.

The [chat composer](../desktop/src/chat.blood) reads the focused field’s caret or selection when Shift+Enter arrives. If it cannot verify the field, draft revision or selection, it leaves the draft unchanged. On each Blood upgrade, compare the [desktop event loop](../desktop/src/turn.blood) with `Runner.next`, recheck the Linux event limits and rerun the [window and workspace tests](../desktop/src/shell_tests.blood). Blood 0.0.20 queues up to 255 events per window and reads up to 64 per poll. The composer allows four polls to process a queued mouse release before scrolling another row.

On private X11, narrowing a full chat selection to the last letter and switching tabs in build `ae1cd9c9` left the entire draft selected on return. In build `8945bb01`, the [recovery test](../tests/recovery.py) replaced only that letter. A caret moved without typing survived Quit, and a forward selection survived a forced stop. Separate checks covered selecting `é` in a multiline draft and clicking before Shift+Right.

In build `8945bb01`, dragging in either direction left the caret where the mouse went down. On private X11, the [desktop test](../tests/desktop.py) copied exactly `iiii` from `iiiiWWWW` in build `2324e9b3`. Typing immediately after a backward drag replaced only the selected text. Separate checks covered wrapped lines, combining marks and a selection ending on a Hebrew line. A backward selection survived a tab switch and a forced restart without sending the draft.

On private X11, build `ed3ac64f` scrolled to either end of a [12-line draft](../tests/desktop.py) when the pointer stayed above or below the composer during a drag. Releasing over **Send** left the draft unsent. With 64 wheel events queued, mouse release, Copy and Cut each used the same 35-byte selection.

In four separate X11 checks on `d165cfb7` with drafts over 1 MiB, releasing the mouse, pressing Ctrl+C and reading back the exact 703-byte selection took 51.7–54.3 ms.

In [native tests](../desktop/src/shell_tests.blood), forward and backward selections in a two-row pane ended at the intended soft wrap. Typing before release replaced only the selection. Ctrl+O followed by Escape ended the drag even with the mouse button held. The composer skips drawing the full draft behind the wrapped rows and keeps the native text visible during composition.

Simulated composition immediately after Down inserted `é` on the correct row. After a resize rewrapped the draft, committing `é` or canceling and typing it replaced only the backward selection. The caret landed just after `é`. Undo restored the original text and selection direction. In both the composer and Blood’s native field, a click cancels the temporary text before placing the caret, so characters beyond it can shift under the pointer.

With the caret before `d` in `abc\ndef`, build `8945bb01` deleted the first `a` when Right, Up and Backspace arrived before the next redraw. In `2324e9b3`, typing `x` next left `xabc\ndef` in both the checkpoint and clipboard.

After switching back to the chat window with Alt+Tab, Up moved the caret to the first line. On wrapped text, End then Down landed at the same position with or without a pause. With the sidebar hidden, Ctrl+W immediately after a click or drag in one tile closed only that chat.

In [native tests](../desktop/src/shell_tests.blood), Tab moved focus to a neighboring chat and Up activated that tile. When Home, End or Escape collapsed a multiline selection, arrow keys and deletion used the new caret position before the next redraw. A delayed Quick Open result left the chat active if the caret had moved. Otherwise the file opened as requested. In both themes, the enabled **Send** and **Stop** icons stayed visible on hover and press.

On the Linux test machine, `雪` copied correctly but appeared as a missing glyph. The fallback font lacks both `雪` and `界`. Native tests simulate composition. Repeat the selection checks on a physical display with a live input method.

Build `9448fe54` passed 34 isolated chat checks. In seven paste cases the draft stayed unsent. The clipboard and checkpoint preserved tabs, Unicode and line breaks, with CRLF converted to LF. Undo restored the previous text in all seven cases.

On private X11, cutting a 1,048,577-byte chat selection in build `2324e9b3` left an empty draft after restart. Neither Undo nor Paste restored it. Build `30f44d7a` [preserved the draft and clipboard](../tests/desktop.py), and the selection survived restart. Cut still worked at exactly 1 MiB. Undo cannot restore a chat draft larger than 1 MiB.

Pressing Home and immediately dismissing the Cut warning kept the caret at the start of the line. Switching chats from the sidebar preserved the selection on return. All 108 keyboard checks gave the same result with and without a pause. In a tiled workspace, Alt+Left and Alt+Right still navigated the active Browser after Tab moved focus into chat.

On private X11, build `cbf1cdec` passed 12 cases with settled and delayed input. After Ctrl+A, Right and Shift+Enter, the [desktop test](../tests/desktop.py) copied all 39 bytes, including the final newline. After Ctrl+A and a click, the newline landed where ordinary typing did. Checks also covered narrowed and second-line selections, Unicode, soft wraps and repeated newlines. Editing each of three chats across two tiles and a detached window preserved both other drafts.

On private X11, typing `new workspace` and pressing Enter immediately after Ctrl+Shift+P could open a blank chat in build `30f44d7a`. In build `73f7d28c`, the [desktop test](../tests/desktop.py) opened a new workspace. From chat and BloodEdit, the command palette, Quick Open, session switcher and project text search accepted the full query before the first redraw. In [native tests](../desktop/src/picker_tests.blood), Escape restored focus to the chat reached with Tab. Typing replaced only its selection and left the other tile untouched.

On private X11, sending Ctrl+T and a local URL together from a native field left the address blank in all five checks on build `02a00256`. In build `d165cfb7`, all eight checks with and without a pause copied the full URL before Enter. Each page loaded once. A detached window also loaded its page once and preserved both drafts. [F6 then Ctrl+T](../desktop/src/picker_tests.blood) kept focus in the address bar across a redraw, while Ctrl+T then F6 focused the sidebar.

In the [WebKit test](../browser/test_webview.py), the helper discarded `mi` and Enter queued for the page after each of the four picker shortcuts, then delivered the first `z` exactly once when the page regained focus.

On private X11, [Ctrl+Shift+B](../tests/organization.py) hid and restored the sidebar while Terminal kept focus, the unfinished command and its caret position. Plain Ctrl+B still reaches the shell. The [row tests](../desktop/src/organization_tests.blood) verified 28-point targets and inactive three-point gaps in grouped and flat lists. The desktop checks also covered keyboard selection and dragging a session into its own window and back.

Each [window](../desktop/src/windows.blood) uses its own display scale for shell borders. A scale change alone leaves focus and checkpoint data untouched. Recovery keeps the live scale of an already open window. [Scene tests](../desktop/src/organization_tests.blood) simulate simultaneous 1× and 2× windows, switching focus and returning to a hidden workspace.

On release build `a83173ac`, all eight [offscreen checks](../tests/test_display_scale.py) found one-pixel pane and search borders in both themes. On private X11 at 1×, the welcome screen, chat and editor had one-pixel side borders. The editor kept them when detached and returned. These checks cover panes drawn by the shell. The desktop also passed full-screen and workspace switching checks.

Under a private KWin Wayland compositor, an 800 × 600 window moved four times between virtual 1× and 2× outputs. The client buffer stayed at 1600 × 1200. All four borders measured two buffer pixels on the 1× output and one on the 2× output, consistent with one pixel at either output scale. These captures precede compositor resampling. Verify the [interaction checks](design.md#interaction-checks) on physical monitors.

On private X11, the [Browser lifecycle test](performance.md#browser-lifecycle) paused the helper, moved a tab back from a detached window and immediately closed the empty window. Build `7bf167c1` lost both pages. On release build `5e87c0da`, the old window stayed hidden until the helper resumed, then closed. Both tabs kept their state and processes without reloading. The [bridge test](../browser/test_webview.py) also covers a window closing before the helper starts.

In the [offline agent test](../host/test/agent.py), closing a detached window returned the shared tab with its form draft intact. The agent verified the draft again while access to a previously revoked tab stayed blocked. The [handoff tests](../desktop/src/control/handoff_tests.blood) kept access scoped to the same tab and document through repeated moves and revoked it on workspace switch.

The [offline chat test](../host/test/chat_stream.py) reopened a thread with a 32 KiB answer, repeated one update and delayed another until after an approval arrived. One fresh snapshot recovered the reply and pending approval. The draft survived, the final reply matched the provider text byte for byte and the provider received one denial. Repeat this [traffic measurement](performance.md#chat-stream-recovery) with a real provider and devbox.

A successful [`chat.send` acknowledgement](../desktop/src/transport.blood) clears only the submitted draft revision. In three private X11 runs, build `c6379ef1` cleared an unchanged prompt and kept an identical prompt retyped while the relay held the acknowledgement. The clipboard and checkpoint both confirmed the new draft after streaming began. [Native tests](../desktop/src/recovery_tests.blood) also preserved a selection through recovery and kept Redo available after Undo restored the submitted text.

On private X11, the [chat test](../host/test/chat_stream.py) delayed a file read from a diff until the user opened Terminal. Terminal kept keyboard focus and ran the next command. Clicking a numbered addition opened BloodEdit and selected `Café au lait` with its leading and trailing spaces. Returning through the file heading preserved the unsaved text and selection. After the test appended a character to the line, clicking the addition again showed a warning and left that character selected. The relay recorded two file reads, no writes and no agent requests.

[Line links](../desktop/src/chat_diff.blood) cover nonblank additions in complete, supported Git hunks. Deletions and unnumbered lines stay plain text. In a large diff, use the file headings to open changes beyond the last numbered link.

| Available in the preview | What to verify on a candidate |
| --- | --- |
| [Keyboard navigation and session names](design.md#sidebar-grouping) | Run `scripts/test-desktop --organization`. Move and rename tabs across multiple windows. Use Back, Forward and the address field from inside a page. Repeat the [interaction checks](design.md#interaction-checks) at both display scales and in both themes. |
| Search saved files and jump into a draft | Run `scripts/test-desktop --search`. Check repeated matches, Unicode and stale results in a checkout with unsaved edits. Repeat with read-only access on a devbox. |
| [Share an existing page](browser.md#share-a-page-you-already-opened) and supervise grants | Run `scripts/test-agent`, then repeat the [Browser acceptance run](browser.md#first-acceptance-run) with a real provider. Start with a partially filled form. Keep typing in the editor while the agent uses it. Move the tab between windows. Test pause and revocation from another app and loss of access on workspace switch. Check late replies and stale references. |
| [Recover from a rejected address or helper loss](../browser/README.md#integration-test) | Run `/usr/bin/python3 -I browser/test_desktop.py out/bloodos`. A refused first open leaves a blank tab available for retry. A rejected replacement preserves the existing page and its committed address. If the helper exits while a detached window is closing, the window must finish closing without replaying navigation. |
| [Forward a devbox preview](../browser/README.md#remote-previews) | Put distinct fixtures on the same loopback port on both machines. Open the approved forward as a user and as an agent. Both must reach the devbox. Drop the tunnel and check that neither reaches the local fixture. Require a fresh mapping and permission to resume. |
| [Incremental chat updates](../host/README.md#state-and-trust) | Run `node host/test/run.mjs` and `scripts/test-desktop --chat-stream`. Verify that a missing update triggers one refresh without duplicating text, losing the draft or repeating a decision. |

## C. Qualify a public Linux release

Keep the [preview archive](toolchain-packaging.md) private while distribution checks are open. Record the commit, build profile, host revision, display backend, test results and outstanding failures for each candidate.

On a private X11 display, the [installer test](../tests/install_linux.py) switched from the desktop built at `e904373` to `dbdd321` and back, both using BloodCode `33d56af`. The current installer refused to upgrade or remove a running desktop. After each switch the original checkout restored its unsent chat, unsaved editor text, session IDs and split layout. Changing the default checkout kept each project's drafts separate. Removal left both checkpoints intact. This run covered two clients with the same host revision and checkpoint format.

In an isolated Linux home directory, the installer preserved files that replaced the menu link just before [removal](toolchain-packaging.md#remove-the-app) and during cleanup after a failed first install. It also preserved a link whose target differed only by a trailing `/.`. When another file appeared during restoration, both files survived and the installer printed the first file's location.

- **Installation and upgrades.** After a release build, run `scripts/test-distribution` and `scripts/test-installation`. CI uses one build for the reinstall. For an [upgrade and rollback](toolchain-packaging.md#upgrade-or-roll-back), build and package a previous trusted revision in a separate source tree, then run `scripts/test-installation --previous /absolute/path/to/previous/tree` from the candidate tree. The test runs both installers. Verify draft and layout recovery after switching builds and check which data remain after [removal](toolchain-packaging.md#remove-the-app). Repeat on a clean machine with only the documented runtime dependencies.
- **Real work.** Run the [development demo](mvp.md#the-demo) with an authenticated provider and two client machines. Repeat the [release checks](mvp.md#release-checks) against the integrated BloodEdit view. Exercise disconnects, suspend, moving live tabs and repeated WebView startup and shutdown over a workday. Track surviving processes, file descriptors and memory.
- **Security and privacy.** Review host authorization, agent grants, WebView isolation and the update path. Check which data leave each machine. Document retention, deletion and any telemetry. Inspect logs and public test artifacts for credentials, project contents, prompts and browsing data. Provide a private vulnerability reporting channel.
- **Distribution.** Original BloodOS contributions use the [MIT license](../LICENSE). Check the [third-party notices](../NOTICE.md) and resolve redistribution of the pinned BloodCode host. Obtain explicit approval to publish binaries. Verify a signed release and reject a modified download before offering installation instructions.

### Performance evidence

Run `scripts/test-desktop --stress` for the [local workload](../tests/stress.py). Each set includes a 100-message offline chat, a 100 KiB file and a shell with 1,000 lines of scrollback. Keep older draft-only runs separate. Report the input driver and screen readback method alongside the results.

Release `d165cfb7` repeated the [sidebar measurements from `670b5069`](performance.md#local-sidebar-measurements) on Xvfb configured for Mesa lavapipe. [XTest](../tests/x11_echo.py) sent keystrokes and `XGetImage` checked calibrated glyph pixels. Across all three sidebar states at three and 63 sessions, the highest p95 visible echo was 15.44 ms in chat, 17.71 ms in BloodEdit and 39.63 ms in Terminal.

Settled desktop PSS grew from 191.2 to 224.2 MiB (+33.0 MiB). In 60-second idle samples, the desktop used 0.32% of one core at three sessions and 0.35% at 63. Sidebar changes preserved the active session, caret and selection anchor.

The [RTX 5090 run](performance.md#hardware-gpu-on-private-x11) met the typing and memory targets on Xvfb. Desktop idle CPU exceeded the budget in both workloads, reaching 1.03% of one core at three sessions and 1.05% at 63.

[Idle traces](performance.md#idle-cpu-by-thread) showed 12 synchronous X11 requests per turn on `4de3b4f6`, down from 18. One repeat RTX 5090 run narrowly met the desktop CPU budget at 0.98% and 0.97% respectively. Repeat the 60-second samples on a physical display and verify border thickness when moving windows between monitors with different scales. Physical display latency remains unverified.

Run `scripts/test-desktop --browser-lifecycle` for the short WebKit check. A [ten-cycle release run](performance.md#local-webkit-baseline) on Xvfb with lavapipe preserved the first page, released all observed WebKit processes and restored the desktop descriptor count each cycle. One open fixture page added 224–314 MiB of client PSS.

In [two cycles with the desktop on an RTX 5090](performance.md#two-live-browser-pages), the second tab added 142.8 and 67.8 MiB of client PSS. Both pages kept their state through tiling and switching. After the helper exited, client PSS was 2.6 MiB above baseline in each cycle. Check for growth over a full workday with real pages, window moves and suspend.

After [20 native editor moves](performance.md#native-window-lifecycle) and 30 seconds idle, desktop anonymous PSS on lavapipe was 136.3 MiB on `cbf1cdec` and 61.8 MiB on `ad39705c`. On the RTX 5090 it was 97.0 and 64.0 MiB respectively. All four runs preserved the unsaved draft.

Across six [paired BloodEdit measurements](performance.md#typing-during-cleanup) on Xvfb with lavapipe, keys sent during deferred cleanup took a median 4.294 ms longer to appear than idle controls without a window move. Repeat on a hardware GPU, measure physical display latency and track memory as windows close and reopen throughout a workday.

Compare measurements against the [performance budget](mvp.md#performance-budget) on local and remote hosts. Record launch times, input latency, idle CPU and memory separately for the desktop, host and WebView processes. Report both the software renderer and a hardware GPU. Repeat with live inference and a long conversation to catch stalls during streaming.

## Additional platforms

Qualify native Wayland separately. Test embedding, clipping, focus, trusted overlays and window capture with Xwayland disabled. Run the same [WebView checks](browser.md#engine-feasibility) and desktop workflows on macOS and Windows before advertising support for either platform.

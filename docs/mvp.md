# BloodOS MVP acceptance plan

Ship a native development desktop with a flat list of **app sessions**. A BloodCode chat, a Terminal shell, a file in BloodEdit and a Browser tab each count as one session. BloodOS owns navigation, permissions, routing, window placement and tiling.

The [Linux developer preview](../README.md) uses the pinned BloodCode host, a native chat view, a provisional editor, a PTY and WebKitGTK over X11 or Xwayland. The demo and release checks below are targets. The [release roadmap](roadmap.md) distinguishes local test coverage from the work remaining for public distribution.

Use the [OpenCode-inspired workbench design](design.md) for the interface and the [product specification](spec.md) for the wider app family.

## The demo

1. Install BloodOS once per Linux machine. Enable the client on two desktops and the host on a devbox. Enable both roles on one desktop for the local run. Configure one supported provider on each host and pair the clients.
2. On the devbox, choose a dedicated worktree in a disposable Git project with a failing test. Start with Terminal to reproduce the failure. Open a BloodCode chat in the same workspace. Ask the agent to fix the failure, run the focused test and explain the change.
3. Watch output stream into the central conversation. Inspect the proposed command, approve it once and review the resulting diff. Open a changed file in BloodEdit and choose **Tile right** to place it beside the conversation. Grant the agent Find access to that clean view. Keep typing in the composer while it opens Find, enters a known symbol, selects the next occurrence and verifies the matching line.
4. Untile, edit a line, save it and tile Terminal beside BloodEdit. Confirm the worktree with `pwd`, inspect `git diff` and rerun the test. Take Terminal full screen and return to the split without losing the thread.
5. Start the project's import fixture on the devbox loopback interface. Explicitly forward its port and allow the agent to open and control the preview. Keep editing while the agent enters two CSV rows and clicks **Preview**. Select the new Browser row and verify **2 rows ready** across the whole work area. Revoke access.
6. Return to the editor and terminal split. Start a long-running test in Terminal and ask the agent to review the saved change. Disconnect the first client while both are running. Attach from the second desktop. Find the same thread, review the agent's progress, reattach to the terminal and reopen the saved file.
7. Repeat locally. Drag the running terminal out of the window. Create a second workspace, then switch back. Verify the original windows and shell return. Launch against a second worktree separately and check that its files, run and terminal stay independent.

## Shared application contract

Give each [app session](spec.md#app-sessions) a stable ID, app kind, workspace reference and handle to its underlying resource. Resolve the host, project and checkout from the project binding. A tab or window displays a session by ID. Moving a tab, tiling it or reattaching a view preserves that ID.

Reuse the BloodCode fork’s server, provider adapters, `wire` contracts, and SQLite storage. Render one conversation and composer per chat in the BloodOS client. Leave the standalone desktop shell out of BloodOS. The chat contains no project or session navigator, editor or terminal. Supply thread IDs internally where BloodCode RPCs require them. Opening a file, terminal or page requires no conversation or model run.

| Tool | First release |
| --- | --- |
| BloodCode | One chat maps to a persisted host thread and its provider context. Compose a prompt, stream progress, stop a run, answer approvals and inspect diffs inline. Open changed paths as BloodEdit sessions. |
| Terminal | Open an interactive host pseudo-terminal (PTY) in the resolved checkout. Support input, output, resize, scrollback, detach, reattach and explicit close. Keep the same host PTY handle through detach and reattach. A terminated process cannot be resumed. |
| BloodEdit | Open an existing UTF-8 file from a diff or project path search. Support selection, editing, undo, a dirty indicator, manual save and reload. Bind each buffer to its checkout and path. Drafts live on the device until saved or discarded. |
| Browser | One page session uses one live device WebView. Navigation preserves its ID. Closing it ends the session and destroys its temporary profile. |

**BloodEdit integration.** The preview exercises the editor contract with a native Blood document view. The adapter opens a checkout-relative path, supplies text and a base revision, and reports dirty state, save requests and conflicts. The standalone BloodEdit embedding interface remains to be verified. The release requires the same checks against BloodEdit.

**Provider choice.** Start with BloodCode's existing Codex adapter and a user-configured, authenticated Codex installation on the host. OpenCode guides the shell design. The current BloodCode provider notes list the OpenCode backend as disabled. An additional provider implementation is outside this release.

## Native computer use

Expose the [native operations](spec.md#built-in-computer-use) to the authenticated agent over the paired connection. Bind the Find grant to the device connection, environment, workspace, requesting chat session and agent run, and the target BloodEdit session and clean view instance. The client checks that scope on every action and response.

Use `computer.list` to locate the granted view and `computer.observe` to obtain opaque references to its Find controls. Use `computer.act` to open Find, fill its query and select the next match. Verify the line number with a fresh observation.

Keep the editor’s Find state independent of keyboard focus and layout. User takeover pauses control until explicit resume. Revoke on edits, view closure or disconnect. Reject stale references and unsupported targets. This grant excludes file edits, approvals, clipboard access, screenshot transfer, terminal input and Browser actions.

## Browser tabs

Each new page gets a dedicated vertical sidebar tab. Opening or selecting a page never creates or changes a split. An untiled page fills the whole work area when selected. The previous layout stays intact for the return. A page already in a tiled pair simply takes focus within that pair.

Opening a link from a native tool or entering a URL in **New web tab** creates and selects a new tab. This grants no agent access. Ordinary navigation within the page stays in that tab. Returning from an untiled page restores the previous single view or pair, divider, focus, drafts, carets and scroll positions.

Create the tab on demand using the device’s system WebView. For a remote preview, show the selected host, loopback port and forwarded destination before opening it. Keep forwarding explicit and limited to the requested service.

Follow the [Browser contract](browser.md). Each approved `browser.open` creates a new background tab in the workspace. Record the initiating chat and agent run as metadata on the new page session. An open-and-control grant lets the agent operate that tab immediately. Bind control to the device connection, environment, workspace, requesting chat and agent run, target page session and approved origin. Pause observation and input during user takeover or sign-in. Revoke on demand, disconnect, tab closure or origin change. Never replay a browser action or assume a second client inherits the page, credentials or control grant.

## Tabs and tiling

One BloodOS session is a workspace, like a virtual desktop. Each workspace contains native windows. Each window has one vertical sidebar with one row per open session in that window. Choose **Group by app** to collapse sessions under their app names. Grouping changes only the display. A chat never owns the sessions it opens.

Drag a row beyond the window to move it to a new native window in the same workspace. Offer **Move to new window** and an existing destination in the row menu. Switching workspaces hides and restores windows together. Closing a window may move its tabs to a surviving window in the same workspace. Never merge workspaces or discard dirty edits.

Each **New chat** opens an independent session even when BloodCode is already open. Selecting an existing row resumes that exact session. Sessions can share an OS process.

Any app can open first or alone. A user opening a new tab in the workspace gets the full work area. Selecting either member of a tiled pair restores the pair and focuses that app. Both tabs share a workspace and keep separate identities.

Only the user can tile two sessions in the same window, side by side or stacked. Choose **Tile right** or **Tile below**, use the keyboard or drag a row into the work area. Browser can pair with Terminal or BloodEdit with no chat visible. Allow one split per window. Resize the divider, maximize either app or untile without closing either tab. Full screen works for native tools and Browser. It hides the sidebar and window controls while retaining Browser access indicators and revocation controls. Exiting restores the previous layout and sidebar state. See the [design guide](design.md) for interaction details.

Keep the layout, focus, selection, scroll position and drafts on each device per window through disconnects. A second client chooses its own layout. Closing a chat detaches its view and leaves peer sessions and the agent running. Stopping an agent run revokes its grants. A new run in the same chat requires fresh grants. Closing a terminal view detaches from its PTY. Offer save, discard or cancel before closing dirty files. Only saved edits travel to another device.

After a desktop restart, restore from the latest [device checkpoint](../README.md#recovery-and-privacy) once the host confirms the checkout. Recover drafts and layouts on the original device. Reconcile files with the host and attach only to surviving resources. Leave Browser rows blank. Require fresh agent permission.

## Host and client behavior

- **Install and connect.** Bundle compatible native views and host components for the selected roles. Require no per-app installers, Blood SDK or app code downloads on connect. Keep provider setup explicit. Give BloodOS a separate data directory and identity from any live T3 Code installation.
- **Keep work running.** Start the BloodCode server independently of the desktop and SSH connection. Use authenticated loopback on the host. For remote use, carry requests over SSH standard input and output with verified host keys. Forward a preview port only on explicit request. An SSH failure must never silently start a replacement local host.
- **Reconnect.** Mark disconnected views stale. Allow local drafting and disable host actions. Refresh thread state and pending approvals, resubscribe to events and reread files before replacing clean buffers. Reattach to the existing PTY using its sequence position or a fresh snapshot. Detaching a view ends the subscription. Only an explicit close should terminate a live shell. Host restart recovery covers persisted threads and files. Live process survival across host failure is out of scope.
- **Avoid replay.** After a lost reply, reconcile thread state, approval status or file contents before offering another action. Never automatically resubmit a prompt, approval, terminal input or uncertain save.
- **Bind file access to the checkout.** BloodCode accepts a client-supplied `cwd`. Its write handler checks workspace registration, which alone cannot identify the intended checkout. Require the host adapter to derive the authorized root from the host connection for reads, searches and saves. Reject mismatched roots and paths that resolve outside that checkout before dispatch.
- **Save safely.** Use `projects.readFile` and derive the base revision from the complete text with BloodCode's revision function. Pass it in `ifRevisions` to `projects.writeFile`. On `changed_on_disk`, preserve the draft and offer comparison and explicit reload. Block saves from truncated reads and refuse binary files. Revision checks detect stale drafts but cannot guarantee atomicity against arbitrary shell writes.
- **Keep device actions local.** Copy and paste plain text across the native tools and the OS. Confirm every remote terminal paste with the host, checkout and target terminal visible even in full screen. Also confirm local terminal pastes containing multiple lines or control characters. Save a user-requested PNG of visible BloodOS window content locally. Disable automatic clipboard sync, terminal-driven clipboard access and agent access to these device services.

## Headless workflow

Use the same authenticated BloodCode RPCs without mounting a view. Give a test client thread and file read access. Subscribe through `orchestration.subscribeThread`, inspect a completed turn's diff with `orchestration.getTurnDiff` and read a changed path through `projects.readFile`. Verify the expected change with every desktop closed. Check that the host denies `projects.writeFile`, `terminal.write` and approval commands under those grants.

Use host checks for every operation. A terminal grants shell access under the host account. Read-only API permissions cannot confine a program that already has that access.

## Integration milestones

These are the original engineering milestones. For commands to build the current preview and run its offline checks, see [Linux developer build](toolchain.md).

1. **Check compatibility first.** Pin the BloodCode revision. Start with its Blood 0.0.20 pin. Build the chat components, server and shared packages with isolated test data. Render a real Linux window, enter text, test clipboard and PNG capture, and verify SQLite, PTY and provider support. Locate BloodEdit and test whether its view embeds under that pin. Record blockers before selecting another toolchain.
2. **Prove native embedding.** Host a real WebKitGTK view in both full-width and user-tiled Browser tabs on Wayland and X11. Test resizing, clipping, background automation without focus transfer, overlays and window capture. If embedding fails, record the platform blocker. Offer **Copy URL** or **Open externally** only as explicit user actions for manual testing. Neither fallback passes the Browser release checks.
3. **Prove the session lifecycle.** Connect a fresh client to an independent local server. Connect over SSH and test reconnect, including saved credentials. Verify the server survives client exit. Exercise read-only automation and approval refusal with a deterministic test provider.
4. **Prove native control.** Check the pinned Blood UI for semantic controls and targeted input. Test whether a view can isolate Find state and actions in a shared scene. Block unsupported actions if they would move system focus or inject global input.
5. **Connect the workspace.** Bind sidebar rows and window placements to app session IDs. Wire the composer, diff, BloodEdit adapter and PTY into the native layout. Verify full-width Browser activation and explicit tiling. Verify checkout identity, save conflicts, terminal reattachment, preview grants and switching between worktrees. Run the demo with a real provider in an isolated project.
6. **Package and measure.** Install on clean machines, run the local and remote release checks and publish measurements against the [performance budget](#performance-budget).

## Release checks

| Scenario | Pass condition |
| --- | --- |
| Fresh install | Complete the demo with the bundled tools and a configured provider. The remote client loads no local project or local server. |
| Local installation | Run `scripts/test-distribution` with a release build, then `scripts/package-linux` and `scripts/test-installation`. Verify the [per-user launcher](toolchain-packaging.md#install-for-your-account) opens its configured checkout. Preserve recovery data across upgrades and removal. Refuse to remove a modified installation. |
| Independent chats | Choose **New chat** ten times without closing any chat. Enter a different draft in each. Select each row and verify its original draft and caret return. Editing one draft leaves the other nine unchanged. The count stays at ten. |
| Session identity | Arrange ten chats in two real windows, five per window. Drag one tab outside and verify the third window contains the original chat, draft and caret. Move it back via the row menu. Check the same ten IDs and thread associations and no additional agent run. |
| Moving live views | Tear off a dirty editor, a running terminal and a page with a filled form in turn. Verify the draft, shell PID and form values survive. Move a tab out of a split and check its peer expands. Close the extra window and verify every session remains reachable in that workspace. |
| Virtual desktops | Put a split and a separate window in workspace 1. Create workspace 2 and verify both prior windows hide. Open a new chat. Switch back and verify the original windows, rows, divider and focus return without the new chat. Closing the last window of an occupied workspace must never merge its sessions into another. Verify quit catches unsaved edits even in hidden windows. |
| Optional grouping | Put ten chats in one window. Choose **Group by app**, collapse and expand **BloodCode (10)**, then return to the flat list. Verify all ten IDs, drafts, active session, focus and window placements are unchanged. |
| Session navigation | Run `scripts/test-desktop --organization`. Name two workspaces and rename a tab. Reorder it by keyboard and drag. Use the switcher to find its original window. Restart and check labels and order. Verify that clearing an alias restores the live title. |
| Project search | Run `scripts/test-desktop --search`. Jump to a literal hit after a multibyte character. Repeat with a dirty file. Retain the unsaved text, relocate a moved match only when unambiguous and skip excluded paths. |
| Peer tabs | In a fresh workspace, start each app independently. Verify chat, file, terminal and page appear at the same level. Close chat and keep using the other tabs. Reopen the conversation, stop the agent and verify its grants no longer work. |
| Independent views | Start with Terminal alone, then open a file and return to Terminal. Drag the file’s sidebar row to split. Repeat by keyboard in the other direction. Select each member of the pair and verify focus moves without changing the layout. Resize and maximize. After full screen and a disconnect, restore the sidebar, views and divider position. Keep a second device on a different layout. Cancel closing a dirty file. Close and reattach to a terminal without restarting its shell. |
| Approval and access | Deny a requested command and verify it never runs. Pass the headless workflow. Reject paths escaping the checkout, including symlinks. For reads, searches and saves, substitute another registered checkout with the same valid relative path and verify the host refuses each request. |
| Conflicting edits | Change a dirty file from Terminal, then save different text from BloodEdit. The disk change and editor draft both survive. Reject saves from truncated previews. |
| Device recovery | Run [the recovery suite](../scripts/test-recovery). Restart after a crash with a draft, two dirty files, a terminal and a web page. Verify the draft, both edits and live shell return. No page reload, agent action or repeated command occurs. A `--fresh` launch leaves the old checkpoint untouched. |
| Read-only reconnect | Retry a disconnected session with read-only access. Keep drafts on the device. Check that the host and client block saves, prompts, approvals and terminal input until access permits them. |
| Continuity | Drop SSH during a run, during terminal output and after a save before its reply. Rejoin with no duplicated run, approval, command or output. A second client can scroll independently. |
| Native control | A real authenticated agent discovers and uses all three computer operations directly, without a third-party automation CLI, extension or desktop driver. Verify the expected fixture line, unchanged file and layout, and every keystroke in the focused composer. |
| Native boundaries | Deny the grant and verify no view access. With Find granted, reject stale references, approval clicks, attempts to control another view and reuse of the grant in a different workspace. Take over mid-search and verify pending actions stop. Inspect traffic for semantic data only. |
| Agent opens a page | With permission, `browser.open` adds a Browser row alongside the initiating chat in the workspace. Existing panes, divider position and keyboard focus stay unchanged. No right panel or external browser opens. Denying the request leaves the sidebar and page unchanged. |
| Full-width chat | Start with chat alone. The new page gets a dedicated sidebar row without narrowing chat. Select it to fill the work area. Return to the thread and verify the draft, caret and scroll position are intact and the reply kept streaming. |
| User opens a page | From a native split, open a web link and try **New web tab** with a URL. Each selects a new full-width sidebar tab with no agent access. Follow an in-page link and verify the tab ID stays the same. |
| Keyboard in a page | Use Back, Forward and Reload from the page. Confirm the location and page contents agree. Cycle through the address, page, neighboring pane and sidebar using `F6` and `Shift+F6`. |
| Return from a page | Open an untiled page over a split. Toggle full screen, return to the pair and verify both views, divider, focus, draft, caret and scroll position. |
| Explicit Browser tiling | Choose **Tile right** to show Browser and Terminal as peers with no chat visible. Resize, focus each tab and untile. Verify the page keeps its tab ID, form contents and result without a reload and the terminal session remains live. |
| Background browser control | Keep typing in BloodEdit. Without activating the tab, have the agent take a structured snapshot, fill a field, click submit and verify the result in a fresh snapshot. Check that the editor received every keystroke. Select the row and see the same result across the whole work area. Repeat through the remote forward without an automation CLI or extension. |
| Browser handoff | Deny observation and control during sign-in and after revocation, an origin change or a disconnect. Verify an unrelated agent, session or tab cannot use the grant. Drop the reply to a submission and confirm the fixture receives it only once. |
| Existing document | Start with two private tabs. Use [the picker](browser.md#share-a-page-you-already-opened) to share one loaded form. Keep the other hidden from the agent. Pause, resume and revoke from **Agent access** in another app. Share again and reload on the same origin. Verify the grant expires. |
| Preview expiry | Run distinct fixtures on matching ports on the devbox and device. Check the logical preview URL and listener for both user and agent opens. Drop SSH. Verify the preview cannot reach the local fixture. Reconnect and require an explicit reopen and fresh permission. |
| Streaming chat | Compare a populated thread with the [relay projection](../host/README.md#state-and-trust). Inject a repeated update, a skipped update and a late reply. Check the fallback snapshot restores messages, approvals and run status without duplicating text or sending a second turn. |
| Traffic | Inspect BloodOS control traffic separately from WebView page requests, scripts and assets. Conversation, diffs, editor and Browser actions use structured requests, results and events. Only Terminal carries PTY input, output, control sequences, snapshots and grid size. No desktop frames or native UI code travel over the control connection. |
| Device boundary | Copy text to an external editor and paste it into an unsent draft. Capture the window and inspect the local PNG. Verify no clipboard or screenshot traffic and no other windows in the image. In a full-screen remote terminal, paste multiple lines. Verify the destination host and checkout appear and cancelling sends zero PTY input. |

## Performance budget

These are provisional targets. Follow the [Linux measurement guide](performance.md) to run `scripts/test-desktop --startup` and `scripts/test-desktop --stress`. Use a release build, a running host and a saved profile. Record hardware, Linux display backend and refresh rate. Run locally and over SSH with a 100 ms round trip. Report host costs separately from client costs, including shell and provider processes.

Use a repeatable set of three app sessions with 100 settled chat messages, a 100 KiB text buffer and an idle shell with 1,000 lines of scrollback. Compare one set with the same set plus 20 background sets. Suspend hidden rendering and release idle subscriptions where possible. Measure with no running inference. This tests the three-tool mix. Broader app workloads need later benchmarks.

Run the baseline without initializing a WebView. Then open the fixture once. Record time to first usable page, idle CPU and incremental memory across the client and WebView child processes. Measure again after closing the preview. Report these costs separately.

| Measurement | Proposed target |
| --- | --- |
| Time to interactive | Across 10 fresh launches into one saved thread, median time to accepting input in the loaded composer is under 1 s locally and 3 s remotely. |
| Local input latency | In both workloads, the 95th percentile from keystroke to visible frame stays under 50 ms across 100 keystrokes each in the composer and BloodEdit. Measure terminal echo separately. |
| Memory growth | After 60 s idle, the extra sets of tabs add at most 128 MiB to client memory measured by Linux proportional set size (PSS). |
| Idle CPU | In each workload the client averages under 1% of one CPU core over the next 60 s without updates or input. |

## Outside the MVP

Defer pixel observation and input in isolated views, control of external desktop apps, general browser parity, bundled Chromium, a custom web renderer, office apps, additional providers, general plugin loading, a separate scripting language, language servers, collaborative editing, offline mutation queues, cross-host migration and additional OS clients.

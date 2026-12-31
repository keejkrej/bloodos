# BloodOS desktop design

Opening BloodOS should feel like opening OpenCode and finding the editor, terminal and browser already there. Each BloodCode chat, open BloodEdit file, terminal and browser tab is one **app session**. Any session can fill the window. The [product spec](spec.md) defines what survives a disconnect. The [release roadmap](roadmap.md) separates preview behavior from production targets.

## One workbench

Use OpenCode desktop as the visual reference throughout. Use Hex for utility controls. Draw the shell in native Blood UI and let the system WebView render web content. The linked Rust sources define the reference theme. The flows and thresholds below are design targets. See [current keyboard shortcuts](../README.md#keyboard-shortcuts) for the Linux preview.

- **BloodOS owns navigation.** Its collapsible vertical sidebar lists the open sessions in one window. The session switcher searches across windows and workspaces. Give each row an app icon, a title and accessible status labels. Identify the current desktop separately from the host and checkout.
- **BloodCode displays one chat.** Align messages, inline actions, approvals, diffs and the bottom composer to one centered column. When a reader scrolls up, hold their position as replies stream in and offer **Jump to latest**. Leave project selection, session switching, tabs, window placement and terminal access to BloodOS.
- **BloodOS connects the apps.** Selecting a changed path in chat asks the shell to open or focus a peer BloodEdit session at that line. Starting a shell opens a Terminal session in the checkout and shows its actual working directory. A link back to the requesting chat is optional context. It confers no ownership or access.

## Workspaces and windows

A workspace is one BloodOS desktop. Start with one window. **New workspace** hides all windows of the current desktop and opens an empty window on another. Use **Rename workspace** to give it a local name. The **Switch to** commands in the palette and workspace menu use that name. Switching back restores the windows, active tabs and splits. Changing desktops leaves the project checkout alone.

Drag a sidebar row outside the window and release to move the tab into its own native window on the same desktop. The row menu offers **Move to new window** and destinations on this desktop. Move the session once, preserving its ID and state. If it was tiled, expand its former partner. A drag inside the work area is a separate gesture for tiling.

On Linux, `Ctrl+Q` and `Ctrl+Shift+Q` close the focused native window. Keep its sessions reachable from another window on the same desktop. If this is its last window and another desktop exists, switch desktops and retain the occupied workspace for return. An empty workspace can disappear. Never move sessions into another workspace implicitly. Choose **Quit BloodOS** in the command palette or workspace menu to check for dirty files and exit all desktops.

Show the active host and access level in the workspace menu. Keep the checkout path and [local recovery details](../README.md#recovery-and-privacy) available there. After a restart, signal recovered drafts and let the user review them before sending or saving. If recovery is unavailable, explain why. On a conflict, offer **View disk** and **View draft**. Choosing **Keep draft** still requires an explicit save.

## Sidebar grouping

Offer **Group by app** and **Ungroup sessions** to switch between grouped and flat lists. Both presentations use the same flat set of session IDs.

- In the flat list, show all rows at the same indentation. In **Group by app**, fold rows under app headings such as **BloodCode (10)**, **BloodEdit (2)**, **Terminal (3)** and **Browser (1)**. Count open sessions in the window, including collapsed rows. A collapsed heading still signals the selected session, active agent access and requests awaiting attention.
- Click a heading or press `Enter` on it to expand or collapse. Select a row to return to that session. On BloodCode, Terminal and Browser headings, **New** creates a session directly and reveals its row. Give untitled chats distinct names such as **Chat 1** and **Chat 2**.
- The BloodEdit heading offers **Open file**. Selecting an open path in this window focuses its existing tab. Other paths open an editor session. Cancelling the picker creates none. Untitled editor buffers are outside the MVP.
- A heading only arranges rows. Changing grouping or collapsing a heading preserves the selected session, pane layout and running work. It never creates or closes sessions.

Focus a session row and press `F2`, or choose **Rename session**. The alias affects the sidebar and switcher on this device. The underlying file, thread, process or page keeps its identity. Clear the name to restore the live title. Recovery checkpoints include explicit names.

Drag a row within the sidebar to reposition it. Use `Ctrl+Shift+Up` or `Ctrl+Shift+Down` to move a focused row by one place. In grouped mode, movement stays inside that app's group. To search all open tabs, press `Ctrl+Shift+K` and enter an alias, title, app, workspace or window name. Selecting a result activates its original window, even on a hidden desktop.

## Vertical tabs and tiling

In an empty workspace, offer **New chat**, **Open file**, **New terminal** and **New web tab**. Files, terminals and web pages open without creating a conversation or running an agent. For example, the **Importer** workspace could show four sibling rows named **Fix import**, **main.blood**, **Terminal 1** and **localhost:3000**.

Every **New** action in the current workspace immediately adds and selects a fresh session. Press **New chat** three times to get three sibling rows, each with its own history, draft and scroll position. Skip any intermediate app manager or session picker. Selecting an existing row returns to that session. **Open file** targets the selected path.

Use `Ctrl+O` to find a file by name. `Ctrl+Shift+F` searches saved project files for literal text. Selecting a hit opens or focuses its editor in the current window. Preserve the draft when the file is already open. If the original match moved, jump only when its new position is unambiguous. `Ctrl+F` searches the open buffer, including unsaved edits.

Each sidebar tab points to an app session. Windows and tiles reference session IDs for placement. Ten distinct chats arranged five per window are still ten peer app sessions. Moving a tab between windows, tiling it or restoring a layout reuses its session and leaves the running work intact.

Start with one app filling the work area. Only the user can pair two tabs in the same window. Any two apps can share the space, including two chats or Browser beside Terminal. Mark each tiled row with a position icon. Announce placement and focus to screen readers.

1. **Switch.** Selecting either member of a visible pair focuses it. Selecting an untiled tab gives it the whole work area and preserves the previous pair for return. Selecting a member again restores the pair. Switching workspaces saves the layout, drafts, carets and scroll positions on this device. Other clients choose their own layouts.
2. **Tile.** With one tab active, drag another sidebar row into the work area. Its keyboard-accessible row menu also offers **Tile right** and **Tile below**. Start with equal shares. Drag the divider or use its focused arrow keys to resize. Replacing a member of an existing pair also requires an explicit tiling action. Limit the window to two tiles.
3. **Focus and untile.** **Focus current session** fills the work area until you choose **Restore split**. **Full screen** also hides the sidebar and header. Reveal the exit and command controls at the top edge. Exiting restores the sidebar state, divider, views and focus. **Remove split** ends the pairing and leaves both tabs open with the active one filling the work area.
4. **Adapt.** Collapse navigation before squeezing tiles. If either would fall below 420 × 240 pt, show only the focused one. A header button opens the sidebar as an overlay. Selecting the other tiled row brings its view forward. Restore both when space returns.
5. **Close.** Prompt to save, discard or cancel before losing edits. Closing a paired tab expands its peer. Closing a terminal tab detaches its view. Offer running shells for reattachment. Ending a shell requires a separate action. Closing a chat removes its row and leaves the agent running and every other view open. Resuming the conversation restores the same chat session. Stopping the agent separately revokes its access to live views.

## Native view control

For [built-in computer use](spec.md#built-in-computer-use), show a native request naming the agent, thread, host, file and requested action. Explain that the agent can use Find and read the match location in one saved BloodEdit tab. Offer **Allow Find** and **Deny**. Only the user can grant access. Keep approval prompts, credentials and security controls outside the agent’s view.

Mark the file’s sidebar row and pane header with the agent’s name and **Find active**. Keep **Take over** and **Revoke** reachable from a trusted shell control even with the sidebar hidden or another pane full screen. The editor can highlight a match without moving the user’s focus or intercepting typing in another pane.

Pause agent observation and input immediately on takeover or direct user interaction with the granted view. Cancel pending actions and discard late results. Resume only by explicit user action while the grant is valid. Revocation, closing the tab, unsaved edits or disconnection require a new grant. Browser access and Terminal permissions remain separate.

## Browser tabs

Every web page gets a dedicated row in the vertical sidebar. Opening or selecting a page never creates or modifies a split. An untiled page fills the work area when selected. A user can explicitly [tile the page](#vertical-tabs-and-tiling) with any other app. Selecting an already visible page focuses its tile. Keep agent controls reachable even in full screen.

**Open a page yourself.** Follow a web link from a workspace tool or choose **New web tab** and enter a URL. Select the new page immediately. The agent has no access unless you grant it. Links within the page and ordinary navigation stay in the same tab.

**Let an agent open a page.** While you edit a file, an agent can request `browser.open` for the running development server. A native request names the agent, requesting thread, origin and destination. Offer **Open only**, **Open and read**, **Open and control** and **Deny**. On approval, add a row such as **localhost:3000** to the workspace. If **Browser** is collapsed, update its count and attention indicators in place. The row’s details can show **Opened by Fix import**. Keep the current selection, typing focus and pane arrangement.

With control granted, the agent can immediately drive the [same live WebView](browser.md) in the background. Ordinary actions within the grant need no further prompts. Select the sidebar row to watch the same page without reloading it. To [share an existing page](browser.md#share-a-page-you-already-opened), choose the tab in the native picker and review its origin before granting access to that document.

**Return to work.** After viewing an untiled page, selecting the previous tab or closing that page restores the original single view or pair, divider, focus, draft, caret and scroll position. Preserve replies that streamed while the page was active. Keep the same WebView, history and form state across tiling, resizing and untile.

Keep navigation, the committed origin and a **Local** or **Forwarded** destination with host and port in the tab’s native header. Derive these labels from the client’s navigation and forwarding state. A page title never identifies a trusted destination.

- **Supervise.** Open **Agent access** from the sidebar or command palette. Show the run, host, target and access level. **Pause**, **Resume** and **Revoke** work without selecting the page. Keep the palette available when the sidebar is hidden or another app is full screen. Prevent page content from drawing over these controls or intercepting their input.
- **Take over.** Pause observation and input before the user intervenes in the page or signs in. Wait for explicit resumption. Changing origin, stopping the agent, closing the page or detaching the client ends agent access. Restoring a layout or reconnecting must never restart control automatically.
- **Contain.** Clip the WebView to its assigned bounds on resize. Keep shell shortcuts and the full-screen exit available while the page has focus. If a native overlay cannot cover the WebView reliably, hide it while the overlay is open. Verify local PNG captures include the visible page and shell controls. Report a capture failure if the page is missing.

## Native theme

Use the [OpenCode sidebar](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/apps/desktop/src/shell/view/sidebar.rs#L33-L35) at 240 pt by default, adjustable from 136 to 640 pt. Follow the [48 pt header](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/crates/opencode-ui/src/style.rs#L326) and [composer geometry](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/crates/opencode-ui/src/style.rs#L139-L148). Cap message width at 696 pt with 12 pt dock gutters and a 10 pt composer radius. Let code and terminal content fill their panes.

Use [Inter](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/crates/opencode-ui/src/style.rs#L18-L26) at 13/16 pt for controls, weight 440 for normal labels and 530 for emphasis. Use 12/16 for metadata, 14/22.4 for replies and [IBM Plex Mono](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/crates/opencode-ui/src/style.rs#L87) at 13/20 for code. Measure the actual monospace font before sizing terminal cells.

Map [OpenCode’s desktop theme](https://github.com/anomalyco/opencode/blob/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop/apps/desktop/assets/theme.json) onto native [BloodOS theme roles](../desktop/src/widgets.blood). The preview starts dark on first launch. Choose **Use light theme** in the palette to switch every pane together. A recovered layout keeps the chosen theme. The launch flags `--light` and `--dark` override that choice.

| Shell role | Light | Dark |
| --- | --- | --- |
| `Canvas`, `TerminalBackground` | `#FFFFFF` | `#161616` |
| `Sidebar` | `#FAFAFA` | `#080808` |
| `Surface` | `#FAFAFA` | `#242424` |
| `SurfaceRaised` | `#F2F2F2` | `#2E2E2E` |
| Selected sidebar row | `#F0F0F0` | `#212121` |
| `Text`, `TerminalForeground` | `#161616` | `#FAFAFA` |
| `TextMuted` | `#5C5C5C` | `#AEAEAE` |
| `Accent` fill | `#3B5CF6` | `#3B5CF6` |
| `Focus` accent | `#3B5CF6` | `#A2BCFF` |
| Panel border | `#DCDCDC` | `#303030` |

Use [Hex’s display-scale hairlines](https://github.com/anomalyco/hex/blob/db19cec90a3f45c548ab5104fa70ba1e5fccedad/src/rune_ui/controls/paint.rs#L35-L52) for one-physical-pixel dividers. For compact controls, use [Anomaly’s Workspace profile](https://github.com/anomalyco/anomaly-rune-ui/blob/305438003cf5aa693937a90515872eba1b53c4e8/crates/anomaly-rune-ui/src/theme/profiles.rs#L52-L73) with 30 pt rows, 16 pt icons and 4 pt navigation gaps.

## Interaction checks

Keep a visible focus ring and accessible names for icon buttons. `F6` and `Shift+F6` cycle between the sidebar, visible panes, Browser address field and loaded page. `Ctrl+Tab` and `Ctrl+Shift+Tab` select another session in this window. `F11` toggles full screen and `Ctrl+Shift+P` opens the command palette. Include **Show sidebar** in the palette, leaving full screen when needed.

In the sidebar, arrow keys move focus, `Enter` activates a row and `Shift+F10` opens its menu. Pass local bindings through in BloodEdit and Terminal, including `Ctrl+K`, `Ctrl+C` and `Esc`. An open dialog owns its keys and restores focus on dismissal.

Before any remote terminal paste, show the host, checkout and target terminal with **Paste** and **Cancel**. Keep this confirmation visible even in full screen. Also confirm multiline text or control characters in local terminals. Cancelling must send zero input bytes.

After a release build, run [`/usr/bin/python3 -I -B tests/test_display_scale.py`](../tests/test_display_scale.py) on Linux. It renders the welcome screen offscreen in both themes at 1440 × 900 and 800 × 600, each at 1× and 2×. It checks the image dimensions and samples the pane and search box borders for a single physical pixel.

Verify the following flows with the keyboard and compare live window captures at those sizes, scales and themes. On a mixed-scale desktop, place one window on each monitor, switch focus and move a window between monitors. Check that the borders track each window’s display scale independently.

1. **Prompt and review.** Load a thread. Keep the header and composer in place while history loads. Show an approval inline with the proposed action and its target. Confirm a streaming reply never takes focus away from the editor.
2. **Edit and save.** Open a diff location, type and return to the conversation. Choose **Tile right** on the file’s sidebar row. Confirm the dirty marker and caret survive. On a stale save, retain the draft and offer comparison with the host version before any replacement.
3. **Run and reconnect.** Choose **Tile below** for Terminal, run a command and enter full screen. Check that the terminal grid fills the window. Interrupt the connection. Keep the last output visible, mark it stale and block input. Reattach without resending the command. Exit full screen and check the previous layout. Verify a second client can focus a different pane independently.
4. **Inspect a live page.** Approve opening and controlling a forwarded preview. Keep typing in BloodEdit while the agent uses the new tab. Pause from the sidebar, select the page and verify the agent’s changes at full width. Return to the editor and verify the previous layout and caret. Explicitly tile the page with Terminal, resize and untile. Verify the form state survives. Take the same page full screen to log in. Verify the agent receives no observations and cannot act while paused. Revoke access, reconnect and verify the tab remains under human control.
5. **Find a line together.** Keep typing in the composer while an agent searches a saved file beside it. Check the highlighted match against the reported line. Verify the file and clipboard are unchanged. Take over mid-search, then revoke access and confirm the agent can no longer read the result.
6. **Work without a chat.** Start with a web page, then open a terminal and file. Check that all three rows are peers and that no conversation appeared. Open a chat, then close it and verify all three views keep their state.
7. **Rearrange sessions.** Press **New chat** three times, type a different draft in each and revisit them by row. Continue to ten chats, five in each of two windows. Move one chat across, tile it with another and untile. Verify that the workspace still has the same ten session IDs, every draft survives and no new agent starts.
8. **Group by app.** Bring the ten chats into one window. Collapse **BloodCode (10)** while a chat awaits approval. Check that the request remains signaled. Choose **Ungroup sessions** and verify the same selection, session IDs and layout. Restore grouping, choose **New** on the heading and confirm **BloodCode (11)** reveals the new chat.
9. **Move a live tab.** Fill a form, drag its row outside the window and verify that the same page opens in a new native window. Move it back with the row menu. Verify the form and history survive without a reload. Repeat with a running terminal and compare the shell PID.
10. **Switch desktops.** Leave a dirty file tiled with a terminal and a chat in a second window. Create a workspace, open an independent chat and switch back. Verify the two original windows, layout, focused tab and drafts return. Close the extra window and check that all original sessions remain on this desktop.

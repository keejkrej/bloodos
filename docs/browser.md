# Browser tabs for people and agents

Each page tab is one Browser app session. The BloodOS shell opens and lists it in the workspace’s [vertical sidebar](design.md#browser-tabs) alongside chat, editor, terminal and other app sessions. Any app can open first. The [MVP](mvp.md) lets a developer watch an agent test the running app, take over to sign in and hand the same live tab back.

The session has its own identity in the shell. Its `tabId` identifies the live WebView on the viewing device. Opening the workspace on another device transfers neither the live page nor its profile or grants.

## Open and switch tabs

- **Person.** Follow a web link from a native tool or enter a URL in **New web tab**. BloodOS creates and selects a new Browser tab in the current workspace without requiring a conversation. It starts without agent access. Ordinary navigation within the page keeps the same tab and history.
- **Agent.** An approved `browser.open(url)` creates a new background tab. It leaves the current selection, layout, keyboard focus and full-screen state intact. Selecting the row shows the same live page the agent is using.

Opening or selecting a page never creates or changes a split. An untiled page fills the whole work area. Returning to the previous view restores its single window or tiled pair, divider, focus, draft, caret and scroll position. Selecting a member of an existing pair shows that pair and focuses the selected window.

Only the user can [tile two tabs](design.md#vertical-tabs-and-tiling) by choosing **Tile right** or **Tile below** from the keyboard-accessible row menu or dragging a row to an edge. Browser and Terminal can occupy the workspace as two equal peers with chat hidden. Neither window owns the other. Resizing the pair or choosing **Untile** keeps both tabs open and preserves the live WebView, tab ID and page state.

## Authorize an agent

1. The agent calls `browser.open(url)` through BloodOS. The host routes the request over the paired connection to the device the user selected for this workspace. The client owns the WebView and mediates every operation. This follows the background tab workflow of [Anomaly Browse](https://github.com/anomalyco/browse#readme) without requiring a browser extension, automation CLI or exposed debugging port.
2. Before loading the URL, show a native prompt with **Open only**, **Open and read**, **Open and control** and **Deny**. Approval covers one tab creation for that device, environment, workspace, agent run and exact origin (scheme, host and port). Denial creates no tab or web request. Accept HTTPS and explicitly approved loopback HTTP previews. Reject other schemes, embedded credentials and unapproved redirects.
3. Allocate a temporary profile and an opaque `tabId` stable until the tab closes. Bind any read or control grant to the approved scope, this connection and that ID. Verify the committed origin before allowing page access. Opening alone grants no page access. The developer may also grant access to an existing BloodOS tab.
4. Add a **localhost:3000** row directly to the workspace. Record the requesting agent run ID and any related chat app session ID as metadata. These references confer no access or ownership. Return `tabId`, load state and granted access. With Control, the agent can immediately wait for the page and drive it in the background.

For a devbox, `localhost` in a WebView means the viewing device. Let the user explicitly forward a selected devbox loopback port to a dedicated local listener through the paired SSH connection. Before granting access, show the remote host and service port alongside the actual mapped local origin in the approval prompt. Bind authorization to that mapping. Never resolve a remote agent's loopback request against an unrelated device service. End access if the forward changes or closes.

### Share a page you already opened

The Codex MCP tool `browser_request_tab` takes no arguments. Only the native picker lists available tabs. The agent cannot name a target, inspect the list, or see a title or address before approval. A declined request and a selection that became stale both return `denied`.

1. Choose **Review** next to a loaded, unshared page in the current workspace. Tabs in other BloodOS windows in that workspace are eligible.
2. Check the requesting chat, run, session number, host and target origin. For a forwarded preview, check both the devbox origin and the mapped device origin.
3. Choose **Read only** for observation and waiting or **Allow control** to also permit clicks, typing and scrolling. **Deny** is focused by default. Escape cancels.

The selected page stays in place, with its current form state. Approval gives that run a target for this document only. Reloading, navigating or replacing the document ends the handoff, even on the same origin. Losing a preview forward, disconnecting, stopping the run or closing the tab ends access too. Restoring a workspace never restores a grant.

## Operate on one live tab

These proposed operations take the returned `tabId`. The client assigns each grant a generation number. Bind every request and reference to that generation before queuing or sending it. Serialize actions per tab. Check the active grant, generation and origin immediately before dispatch and again before returning data. Ordinary actions within the grant require no further approval. Visibility refers to the page viewport even when the tab is in the background. Treat page text as untrusted data.

| Operation | Access | Behavior |
| --- | --- | --- |
| `browser.observe(tabId)` | Read | Return a bounded snapshot of visible text and controls with roles, accessible names, states and opaque references. Omit secret values, hidden fields, cookies and storage. |
| `browser.wait(tabId, condition, timeout)` | Read | Wait for a bounded condition such as visible text or an enabled control. Return a fresh observation or a timeout. |
| `browser.fill(tabId, ref, text)`, `browser.click(tabId, ref)` | Control | Control includes Read. Check that the target is still visible, enabled and appropriate for the action. Act once and report the outcome. |
| `browser.scroll(tabId, direction)` | Control | Scroll the page by one viewport and return the new visible range. |

Bind references to the tab, document generation and observed element. Reject stale references after navigation, replacement or a changed target. Require a new observation before retrying. An acknowledged click alone proves nothing about the app's result.

If background input requires foreground focus, report `blocked` and preserve the user’s focus. Keep the bridge private to the client. Never expose arbitrary script evaluation to the agent or BloodOS RPCs to page scripts. Limit the first adapter to supported top-level controls. Return `unsupported` for inaccessible frames, native dialogs, trusted gestures or canvas-only targets that the adapter cannot operate reliably. Hand these steps to the developer. Keep screenshots local unless the user explicitly shares a chosen image.

## Hand off and revoke

Open **Agent access** from the sidebar while a grant exists, or search for it in the command palette. Each entry identifies the controlling run, its chat and the browser or editor target. **View tab** and **Chat** switch to the corresponding session in its own window. **Pause**, **Resume** and **Revoke** work from this panel while another app is visible. Resuming requires fresh references. Revoking leaves the app open.

Keep the control indicator and **Pause** and **Revoke** outside the page, even when the sidebar is hidden. Pause observation and input before the developer interacts with the page, signs in, completes MFA or reviews a sensitive action such as publishing or deleting. Require the user to perform sensitive steps or explicitly approve a specific reviewed action. The WebView keeps its own signed-in state on the device, independent of any Chrome profile.

Pause takes effect immediately, ahead of queued work. Atomically block dispatch and retire the current generation. Invalidate all references, cancel pending waits and reject queued requests. An action already dispatched may still take effect. Discard all results from the retired generation, even after the developer explicitly resumes with a new generation and fresh references.

Closing a chat view leaves the Browser app session open and the agent running. The grant remains scoped to the same tab across focus changes. When the run stops or finishes, access ends and the page stays open for the user.

Explicit revocation, cross-origin navigation, tab closure or disconnect also ends access. This includes a sign-in redirect to a different origin while paused. Require a new grant on return. Cancel pending operations, invalidate references and discard late results. Report `paused`, `access_denied` or `device_unavailable` as appropriate. Never replay a click with an uncertain result. Reconnecting requires a new grant. Closing the preview destroys its temporary profile.

## First acceptance run

Use a disposable import page in the active checkout. Run once locally and once through an approved devbox forward. Start with BloodEdit alone, then repeat with BloodEdit and Terminal tiled.

1. Follow a link from BloodEdit and try **New web tab**. Each action must select a new full-width tab with no agent access. Navigate within the page and verify its tab ID stays stable. Return to BloodEdit and check the original layout and editor state.
2. Approve **Open and control** for the agent and continue typing in BloodEdit. Verify the new background row and unchanged editor focus. Without activating the tab, have the agent observe a **CSV** field, fill it with two sample rows and click **Preview**. Wait for **2 rows ready** and verify it in a fresh observation. Select the row and check the same result fills the work area. Return to the editor and verify every keystroke arrived. A `blocked` result fails this test.
3. Start a `browser.wait` for the signed-in state and queue a click behind it. Take over for a fixture sign-in. Verify the wait is cancelled and no login input or observations reach the agent. Resume on the same origin, then deliver the old wait callback. Verify its result is discarded, the queued click never fires and old references fail. A fresh observation should show the signed-in page.
4. Repeat with Read only, an origin change, explicit revocation and a dropped connection during a click. Verify no unauthorized input, leaked observations or duplicate submission. A second device joining the workspace must have no access to the first device's tab.
5. Explicitly tile the page with Terminal while chat is hidden. Resize the pair and select the Browser row. Check that focus moves to the page and the divider stays put. Open a different page, return to the pair and untile. Verify the original tab ID, page state and terminal session survive.
6. Open a page first in an empty workspace. Verify no chat appears. Start a chat and grant its agent access to the page. Verify both rows sit at the same level. Close the chat view and check that the page remains usable. Stop the agent and verify further observations and input are denied while the page stays open.

## Engine feasibility

Create the system WebView on first use. Follow [Tauri's platform choices](https://v2.tauri.app/reference/webview-versions/) with WebKitGTK on Linux, WKWebView on macOS and Edge WebView2 on Windows. WebView2 uses Chromium internally. BloodOS would ship no separate Chromium distribution.

First prove that WebKitGTK can render in a Blood window on Wayland and X11, both at full width and in a user-created tile. Check event dispatch, focus, clipping during resize, trusted overlays, window capture and the acceptance run above. Measure memory and idle CPU including WebView subprocesses. [Wry's Linux guidance](https://docs.rs/wry/latest/wry/) highlights the GTK container requirement for its Wayland path. Launching an external window fails the tab test.

[Ichor](https://github.com/AdarshJ173/ichor) and [zen-browser-blood](https://github.com/Angroys/zen-browser-blood) show Blood shells around system WebKit. Their embedding compatibility remains unverified. [Blood Browser](https://github.com/context-dot-dev/blood-browser) targets headless automation. Launching another browser would lose the shared live tab this workflow requires.

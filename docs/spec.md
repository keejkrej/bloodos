# BloodOS product and architecture specification

**Product targets** · [Run the Linux preview](../README.md) · [Release roadmap](roadmap.md) · [MVP plan](mvp.md) · [Design guide](design.md) · [Browser specification](browser.md)

## A workday in BloodOS

Open Terminal in a project and reproduce a broken import. Start a chat, ask an agent to fix the import and inspect its diff. Tile the affected file beside the conversation, adjust the fix and save. Start the development server and test the import with the agent in the same Browser tab. Run the project tests, close the laptop and return from another device to see the result.

## App sessions

A **workspace** is one BloodOS desktop session on a device. Think of a virtual desktop with one or more native windows. Each window has its own vertical sidebar and layout. An **app session** is one independently addressable instance of work, such as a chat or a running shell. Sessions are peers across the workspace. A window places sessions on screen and shows one row per open session in that window.

A **checkout** identifies the files and host services behind the work. Several workspaces can use the same checkout. In the Linux preview, `--workspace` selects one local or remote checkout for the whole launch. Creating a desktop changes the window arrangement and leaves that binding in place. Use a separate launch for another worktree. Desktop boundaries alone provide no filesystem or process isolation.

Each session has a stable ID for its lifetime, an app kind, an environment and workspace, and a reference to its backing state. Its identity survives a change of window, renderer or layout. A process can serve multiple sessions.

Choose **New** three times for the same app in one workspace and BloodOS creates three independent sessions, each with a fresh ID and state. Selecting a sidebar row restores that session with its existing ID. Opening an existing file still refers to the same file on disk.

| One app session | Backing state and lifetime |
| --- | --- |
| **BloodCode** | One chat backed by a host thread. Several agent runs can occur in that chat. A client can detach and resume it later. |
| **Terminal** | One host pseudoterminal (PTY) session. Detaching preserves the running shell. Ending the shell ends the live session. |
| **BloodEdit** | One open file and editing context. The saved file lives in the checkout. The client keeps unsaved edits and must ask before discarding them. |
| **Browser** | One live page tab on a device. Navigation keeps the same session. Closing the tab ends the session and destroys its temporary profile. |

**Counting rule.** Two windows with five distinct chats each represent exactly ten app sessions. Moving a chat to the other window, tiling it or reattaching to it preserves all ten IDs. Opening a web page from one chat adds an eleventh peer session.

BloodCode draws one conversation and composer, including inline approvals, progress and diffs. The project’s T3 Code fork is the starting point for the chat and its internal thread and provider state. BloodOS owns the workspace, sidebar, tab and window management, permissions and routing. A request to open a file, terminal or page goes to BloodOS. The new session remains independent of the requesting chat.

The [first release](mvp.md) targets these four kinds of session. BloodEdit is still in development. The [Browser workflow](browser.md) must run inside BloodOS without an external browser, extension or automation CLI.

## Tabs and tiling

The shell should feel like [OpenCode desktop](https://opencode.ai/download) extending into an operating environment. Keep its familiar project navigation, conversation and composer. Render the shell natively in Blood. The [design guide](design.md) draws on [Anomaly Rune UI](https://github.com/anomalyco/anomaly-rune-ui/blob/305438003cf5aa693937a90515872eba1b53c4e8/README.md) and uses Hex for secondary control details.

Drag a sidebar row beyond its window and release to move the same app session into a new native window in the current workspace. Keep its draft, PTY, thread or live page intact. Moving it back uses the same ID. Switching workspaces hides the outgoing windows and restores the incoming windows with their layouts. Never merge sessions across workspaces on switch or window close.

Each window can show a flat list or collapsible groups such as **BloodCode (10)** and **Terminal (2)**. Count the open tabs in that window, including collapsed rows. Grouping leaves session IDs, lifetimes, focus and window layout unchanged.

[Name and organize sessions](design.md#sidebar-grouping) on the device. Renaming a file tab changes only its display name. Search open sessions across workspaces by alias, original title or location. Selecting a result activates its window. Use **Reopen a session** for detached work.

Any session can be first or the only one open. Selecting an untiled view fills the work area and saves the previous layout for return. Opening a view never creates or changes a split.

Only explicit tiling arranges two peer sessions side by side or stacked within one native window. Choose two tabs through the menu or keyboard, or drag a row into the work area. Browser and Terminal can fill that window together without any chat. Resize the divider or remove the split without restarting either app. The [layout rules](design.md#vertical-tabs-and-tiling) preserve the same page throughout.

## What should survive a disconnect?

A new SSH shell can leave you hunting for the right process and its output. Sharing a remote desktop can put both participants in control of one pointer. Automating a web app through its page can tie an agent to an open tab and the current route.

A **host** runs locally or on a devbox. It keeps saved files, threads and live terminal processes. Agents can use authorized host operations without a display. Reattaching to host work must resolve the same checkout and distinguish durable history from processes that have stopped. An adapter may supply a thread ID internally for a BloodCode request. Opening a file, terminal or page requires no conversation.

Closing a chat view detaches it. Other sessions stay open, and an agent can keep working on the host. Stopping a run revokes that run’s access to other sessions. Disconnecting a device ends all live control grants on its connection.

Each device owns its layout, focus, selection, scroll position, unsaved drafts and WebViews. Connecting elsewhere can recover host work without transferring this device state. BloodOS must show when a session needs its original device.

A restart on the same device can restore the [latest private checkpoint](../README.md#recovery-and-privacy). Scope it to the canonical checkout and, for remote work, the SSH alias. Restore window layouts, session names, drafts and selections after host identification. Leave Browser rows blank. Exclude WebView data, service credentials, approvals and agent grants. Drafts themselves can contain sensitive text. `--fresh` skips reading and writing this checkpoint. It leaves host history intact.

Reattach only to confirmed threads and living terminal processes. If an unsaved file changed on the host, preserve both versions for review.

## Testing a web app together

Open a web link from the workspace or enter a URL in **New web tab**. BloodOS selects a new full-width sidebar tab. It starts private to you. Ordinary navigation within the page keeps the same tab.

While you edit a file, an agent calls `browser.open` with the development URL. With permission to open and control that origin, the agent can immediately inspect and interact with the new background tab through structured BloodOS operations. BloodOS adds a peer row for the Browser session. Its metadata records the initiating chat and agent run. This association grants no access. Your editor keeps keyboard focus. Select the row to watch the test across the whole work area. Returning to the previous tab restores the previous single view or split, focus, draft, caret and scroll position.

The client loads the system WebView on demand. BloodOS renders the surrounding controls in Blood and relies on the system engine to render web content. This keeps a custom web renderer and a bundled Chromium distribution out of the installation.

To [share a page already open](browser.md#share-a-page-you-already-opened), select it in a native picker. The agent cannot browse the tab list. Approve observation or control of that document for the requesting run. Changing the document ends the handoff even if the origin stays the same.

Use **Agent access** to pause control before signing in. The client enforces the grant for each action. Revoke it at any time or disconnect to end control. The temporary signed-in profile stays on the device. Resuming the thread elsewhere gives the host no control over the original tab.

Treat page content as untrusted. Page scripts have no automatic bridge to BloodOS operations, host files or the shell. The [Browser specification](browser.md) defines the grant, handoff and release checks.

## What crosses the network?

The design separates presentation, application logic and data. Actual deployments vary.

| Workflow | Presentation and logic | What crosses the connection |
| --- | --- | --- |
| Terminal UI over SSH | The remote program runs its logic and builds a terminal display. A local terminal draws the characters. | Input, text, terminal control sequences and window size changes |
| GUI over remote desktop | The app and its logic usually run on the remote machine, which prepares the display. | Input and encoded screen updates or drawing instructions |
| Web app | The browser renders the page. Logic can run in the browser, on a server or both. | HTML, styles, scripts and assets can be delivered and cached separately from data requests. Servers can also send rendered pages. |
| BloodOS | Native Blood views render locally. The chosen host runs agents, operates on files and owns the shell process. | Structured requests, results and events, including requested file contents and diffs. Terminal also carries input, output and resize messages. |

For a devbox, SSH carries structured requests and events over standard input and output. The host can keep working when that connection closes. Control operations stay structured even when a terminal is active. Only Terminal needs the byte stream from a host PTY. The client draws its own window, so working remotely requires no desktop stream or graphical session on the host.

Chat attachments start with a bounded snapshot. The desktop requests [sequenced updates](../host/README.md#state-and-trust) to avoid transferring the entire conversation on every change. It ignores duplicates. On a gap it reattaches for a new snapshot and uses full snapshots until reconnect.

Browser makes ordinary web requests from the device. The page’s HTML, scripts and assets travel separately from BloodOS commands and PTY traffic. A server bound to the devbox’s loopback address needs [explicit forwarding](../browser/README.md#remote-previews). Show its logical URL and device listener separately. If the mapping expires, clear the affected views, history and grants. Require an explicit reopen through the new mapping.

A remote checkout can open without importing local data or copying the checkout to the device. Text, diffs and terminal output can still be large or sensitive. Limit responses to authorized resources, bound history and measure traffic and latency before drawing performance conclusions.

## Where work runs

The host enforces permissions on its own operations and coordinates storage. The client enforces access to device-local views. The [Linux preview](../README.md) connects a native Blood desktop to a [BloodCode service](../host/README.md) through a Node relay. The service owns threads, files and PTYs for one canonical checkout. The client provides its own chat and provisional editor views.

The host confirms its canonical checkout and effective access level during the [connection handshake](../host/README.md#reconnect-after-a-failure). On reconnect, reject a changed checkout and refresh views before accepting mutations. A read-only connection allows local drafts and file inspection. It cannot issue host writes, run terminals or approve agent actions.

Project search runs against saved files on that host. Return a bounded set of paths or literal matches with line numbers, UTF-8 byte offsets and snippets. When jumping to a result, keep an existing editor draft and check that the match still applies. In-buffer Find runs on the device and includes unsaved changes.

Rendering, execution and storage have independent lifecycles.

| Responsibility | Location | Boundary |
| --- | --- | --- |
| Render a view | Native Blood client on the user’s device | Handle layout, text editing and scrolling over loaded data locally. Terminal input still needs the host for shell responses. |
| Execute a host operation | Application service on the host | Validate a typed request, return a result or structured error and publish state changes. |
| Operate a live native view | BloodOS client on the connected device | Address approved controls directly while the user retains keyboard and pointer focus. |
| Interact with a web page | Browser on the connected device | Check the current grant for each agent request and return only the permitted result. |
| Persist data | Storage selected for the environment | Keep saved files in the chosen checkout. Services own their schemas and storage credentials. |

Longer term, an environment could bind project records to PostgreSQL, attachments to object storage and a source tree to a devbox filesystem. An app declares the operations it needs from each provider.

## The application contract

Each tool owns its domain rules. The [first contract](mvp.md#shared-application-contract) uses BloodCode’s existing interfaces. The longer-term goal is a common way for native views and headless clients to discover permitted operations and observe their results.

1. **Discover.** A client learns which operations the host supports for its role, including versions, input types, results and errors.
2. **Read.** Inspect the active thread, request a diff or load a file at a known revision. Resolve file paths relative to the authorized checkout.
3. **Change.** Validate permissions and the target before acting. A save must detect intervening edits by the agent or another client. Keep the local draft available for review on conflict.
4. **Observe.** Stream progress and changes to attached clients. On reconnect, refresh stale state and indicate any gaps in retained output.

A lost reply leaves a write or command outcome uncertain. Reconcile with the host before repeating an operation. Never replay terminal keystrokes or resubmit a prompt automatically after a disconnect.

## Built-in computer use

An agent can read an authorized file through the host API with every window closed. To show a developer the next match in their open editor, it needs the live view. BloodOS should provide that ability directly, without an external automation CLI, a separate daemon or control of the entire desktop.

The user grants one agent run access to specific controls in one view. The client identifies the requesting chat session and its run separately from the target app session and view. Bind the grant to those IDs, the device connection, environment and workspace. Check this scope on every action and response. Starting another run in the same chat requires a new grant.

| Proposed operation | Behavior |
| --- | --- |
| `computer.list` | Return only granted views and their opaque handles. |
| `computer.observe` | Describe the permitted controls by role, name, state and short-lived reference. Limit observations to the approved task. |
| `computer.act` | Apply an allowed action to a current reference within the view. Reject stale references. Verify the effect with a fresh observation. |

The [first test](mvp.md#release-checks) grants Find in a saved BloodEdit tab with no pending edits. The agent opens Find, fills a query, selects the next match and observes its line number. The file stays unchanged. The user keeps typing in another pane. This requires neither global keystrokes nor clipboard access.

Only the user can approve requests, enter credentials or change permissions. A Find grant excludes file edits, shell input, Browser access and security prompts. [Takeover and revocation](design.md#native-view-control) must stop queued actions and late observations. Disconnecting ends the grant.

Evaluate Blood’s [semantic tree](https://github.com/anomalyco/blood/blob/5902bcddc25fc9ed211ca3a72850d1ce070fb2f9/pkg/ui/a11y.blood#L130), [scene input](https://github.com/anomalyco/blood/blob/5902bcddc25fc9ed211ca3a72850d1ce070fb2f9/pkg/ui/step.blood#L4433) and [control routing](https://github.com/anomalyco/blood/blob/5902bcddc25fc9ed211ca3a72850d1ce070fb2f9/pkg/ui/routing/routes.blood#L748) for native views. Verify compatibility with the pinned release and test focus isolation. The system WebView needs its own [Browser controls](browser.md).

BloodOS sends no screenshots by default. For controls without semantic support, later versions could offer separately authorized capture of one view and pointer or key input confined to it. Controlling external applications would require platform-specific adapters with their own permission boundaries.

## Trust and virtual environments

Enabling an integration requires provider setup and explicit permissions. Reading a file, changing it and controlling a shell are distinct powers. Terminal access can run commands with the host account’s privileges. A checkout path check alone cannot contain that process. The initial design assumes a trusted operator.

For future agent evaluations, provision a disposable environment with a known checkout, test data and isolated external services. An evaluator can check the diff, test results and untouched files. A person can attach to inspect that same run. Keep production credentials and live external effects outside the fixture.

## Performance with many apps

Keep startup work small. Load views and assets on demand. Share rendering resources such as fonts and GPU caches where possible. Suspend unnecessary drawing for hidden views while preserving host jobs and authorized background Browser actions. Bound editor caches, terminal history and active subscriptions. Share subscriptions only within the same access context. Use change notifications and avoid per-app idle polling.

Measure idle and active CPU, GPU and memory use with the shell alone, then with many open and background views. Track input latency and time to open or resume a tool under load. Report device and host costs separately.

## Device services

Clipboard and screenshots belong to the device displaying the view. Support deliberate text copy and paste and a user-initiated PNG capture of the visible BloodOS window saved locally. Full desktop capture is a separate capability.

Both services can expose sensitive information. Keep clipboard contents and screenshots local by default. Make the active host and destination clear before sending text. Pasting into a terminal can immediately send input to a remote process. Never synchronize the clipboard automatically or give an agent ambient access to either service.

## Authoring applications

Use Blood for the runtime, application services, native views and SDK. Share application rules across clients. Pi Roam’s extensible workspaces, T3 Code’s connected environments and Rex’s persistent sessions inform this design.

Aim for a development loop where editing one Blood source file updates the view while the environment stays running. Measure rebuild and reload latency and verify which state survives a code change. Keep a separate BloodScript language out of the initial design. Running untrusted extensions would require an isolation boundary and a restricted host interface.

## One install for the Anomaly app family

Each participating machine gets one BloodOS installation and update path for its roles. A laptop needs the shell, native views and system WebView. A devbox can run just the services. A single machine can do both, with separate processes where useful. Bundle the three core apps and Browser controls with no per-app installer or per-session download of BloodOS code.

Over time, bring more of Anomaly’s tools into the same workspace, starting with apps written in Blood. Give each tool scoped access through the [application contract](#the-application-contract).

## Beyond development

The long-term goal is to spend an ordinary workday in BloodOS on Windows, macOS or Linux. For example, check a customer email against a spreadsheet, document the failing import, share an example row with the coding agent and draft a reply. The agent should be able to work from that row without access to the rest of the mailbox or spreadsheet.

- **Office work.** Start with mail, editable documents, simple tables and basic spreadsheet formulas. Decide which file formats, layouts and formulas must survive import and export before promising compatibility with existing suites.
- **Additional coding backends.** Explore a lightweight adapter to the [experimental OpenCode server API](https://opencode.ai/docs/build/api). Test a pinned bundled or host-managed backend for session resumption, prompts, progress, approvals and change review. Consider a small fork only if those requirements demand it.
- **Browsing.** Defer general-purpose browser features. Opening an unsupported link externally is a fallback and cannot satisfy the in-app development workflow. Specialized activities such as gaming stay outside BloodOS.

## Anomaly integration candidates

These are candidates as of December 2026. No integration has shipped. For each, identify a reusable library or service boundary, test compiler and platform compatibility, and verify licenses, redistribution terms and attribution before bundling code.

| Upstream | Proposed workflow | What to verify |
| --- | --- | --- |
| [Switchblade](https://github.com/anomalyco/switchblade) | Use fuzzy search to find a permitted command and open a tool in place. | Test whether the [private matcher](https://github.com/anomalyco/switchblade/blob/cb2fa9932ad6b6d28c10387e22ec2ac0dad929ad/src/search/matcher.blood#L384) can be extracted and used with BloodOS command names. |
| [Crypt](https://github.com/anomalyco/crypt) | Read and link messages from a demo mailbox. | Test its mail store and server libraries independently of the desktop client. |
| [Bloodshot](https://github.com/anomalyco/bloodshot) | Edit a film project in the shell and run a render on the host. | Identify which parts of the code-first film studio work without a display. |
| [Thorn](https://github.com/anomalyco/thorn/blob/dev/LIBRARY.md) | Run package operations inside a BloodOS service. | Follow its documented in-process API and check the pinned Blood toolchain, dependencies and native linking steps. |

[Hex’s archived Swift project](https://github.com/kitlangton/Hex) points to a [Rust successor](https://github.com/anomalyco/hex/blob/HEAD/Cargo.toml). Dictation could later use a service adapter for software written outside Blood.

# Linux Browser adapter

The native shell loads WebKitGTK 4.1 on the first page open. A private helper runs the GTK 3 main loop through Python GI. Install `bloodos-web.py` beside the executable or set `BLOODOS_WEB_HELPER` to an absolute path for development. It needs a D-Bus session, a working WebKit sandbox and an X11 shell window. Native Wayland windows have no XID and are unsupported. Xwayland compatibility depends on the shell using X11.

## Shell contract

Provide `browser.Native` on the shell thread. Allocate a unique nonzero `u64` ID per live tab. Never reuse IDs. Call `browser.open(id, url)` for a human request or `browser.open_for_agent(id, url)` for an explicitly approved agent request. The latter requires a new tab and pins navigation to the approved origin until user takeover. False means the helper could not start or enqueue a request. Each new tab starts hidden in its own ephemeral WebKit context. Human navigation with the same ID retains the live page session and retires agent access.

Call `browser.place_in(id, title, x, y, w, h)` after layout changes, in device pixels. Blood exposes an opaque shell token, so the bridge looks up the XID with the shell PID and a unique exact title and caches it until the placement changes. Use stable, shell-generated titles. Zero width or height hides the child under an unmapped helper window, including during shell dialogs. `browser.place(id, x, y, w, h)` is a convenience for a single-window shell. Reparenting preserves the WebView, page state and tab identity.

Before destroying an old parent, keep it hidden and send `browser.park(id, source)` once per live page. A matching `parked` acknowledgement contains the source window number as a decimal string. This is safe even if a page was already hidden. Subsequent placements can be queued immediately. Destroy the parent only after all matching acknowledgements or helper loss. Ordinary `placed` events report the destination XID, or `0` for hidden, and do not acknowledge retirement.

Use `browser.focus(id)` for explicit user focus and `browser.blur(id)` to return keyboard focus to the host. A mouse press emits `focus`. Call `browser.reload(id)` to reload or `browser.close(id)` to destroy the tab. Call `browser.shutdown()` at exit.

Watch `browser.fd()` while nonnegative. Drain `browser.next_event()` on readiness. Events have `id`, `kind` and `data`. Display `title` as untrusted text. `url` gives a committed URL and `loaded` gives the origin. `error` carries a diagnostic. ID zero means all tabs disconnected. `shortcut` carries `f11`, `palette`, `f6` or `shift-f6`.

## Control broker

These are shell-only calls. The shell checks the requesting device, environment, workspace, agent run and exact origin, and obtains explicit human approval. For a remote preview the shell must verify the live SSH forwarding grant before opening the mapped loopback URL and retire it on disconnect. The adapter checks top-level navigation and the committed origin. WebKit governs subresource networking. An origin grant does not isolate a site from the network.

On `loaded`, call `browser.grant(id, origin, level)` with `read` or `control` only for an authorized run. Bind the generation in the `granted` event privately to that grant. Never expose it to the agent or page scripts. Pause before user takeover and revoke on disconnect, agent termination or loss of the approved mapping. Discard in-flight responses immediately, including queued messages. `browser.pause(id)` and `browser.revoke(id)` retire the generation. A fresh grant is required to resume. Never replay a click.

`browser.action(id, request)` accepts one JSON object encoded as a string, with a unique string `request` ID, `generation` and `op`. Serialize calls per tab. The `reply` event data decodes to `{ "request": "r1", "ok": true, "result": {...} }` or `{ "request": "r1", "ok": false, "error": "stale" }`. Reads use `observe` or `wait` (substring `text`, five seconds). Results contain `text` and `controls` with `name`, `role`, `enabled` and an opaque `ref`. Each observation replaces the previous reference set. Control adds `fill` (requires `ref`, `text`), `click` (`ref`) and `scroll` (`direction` = `up` or `down`). Re-observe after each action.

Only top-level HTML controls are supported. Recognizable sensitive forms and actions such as publishing or deleting return `sensitive` and pause the grant. This heuristic cannot infer arbitrary page behavior. Only grant control to a preview you trust. Use human takeover for trusted gestures, sign-in or sensitive actions.

## Integration test

Run this from the repository root with Xvfb, xdotool, xwininfo, a C compiler and XCB headers installed.

```sh
xvfb-run -a dbus-run-session -- /usr/bin/python3 -I browser/test_webview.py
```

The test compiles the bridge in a temporary directory, starts a disposable loopback page and exercises real WebKit rendering and control across native parent windows. It checks background fill and click, focus, cancellation, stale references, disallowed navigation, missing helpers and disconnected IPC.

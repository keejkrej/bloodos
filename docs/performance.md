# Measuring BloodOS on Linux

The [MVP budget](mvp.md#performance-budget) sets provisional targets. Run these commands from a checkout with the [desktop test dependencies](toolchain.md#clean-checkout-and-release-checks) on an otherwise idle machine.

```sh
scripts/build --release
git rev-parse HEAD
git status --short
cat out/build-mode out/host/revision
uname -rm
lscpu
scripts/test-desktop --startup
scripts/test-desktop --stress
```

Run the suites one at a time. Each prints a private evidence directory with results, screenshots and diagnostics. Record the CPU, RAM, display backend, renderer, refresh rate and any competing load alongside the source and host revisions. These commands create disposable checkouts, homes and local hosts. The client uses a 1200 × 780 window on a private Xvfb display. Local tests and CI default to Mesa lavapipe.

To try a hardware GPU, pass [the test launcher](../scripts/test-desktop) one absolute path to a trusted Vulkan driver manifest installed on the machine. For example, on a system with the NVIDIA driver installed at this path, run

```sh
BLOODOS_TEST_VK_DRIVER=/usr/share/vulkan/icd.d/nvidia_icd.json scripts/test-desktop --stress
```

In the evidence directory, check the Vulkan loader's `Using` line in `log` for the device and driver BloodOS actually used. A manifest alone cannot confirm hardware rendering. Xvfb has no physical refresh cycle, even with a GPU. The test measures when pixels become readable on X11. It cannot measure when they reach a monitor.

## Launch

[Startup](../tests/startup.py) seeds one saved thread and draft with the offline provider, waits for the host to be ready and closes the desktop. It launches ten fresh client processes against the same running service. Every launch counts. The host, saved profile and filesystem caches are warm. A first installation or cold service start needs a separate series.

Timing starts immediately before launching `scripts/run`. The first timestamp records when the saved reply matches the seed image. The test types `x` into the restored composer and stops when the edited text is visible, including window discovery, X11 input and screen readback. It checks the saved text and caret independently, removes the character and verifies the same host and thread before proceeding. Compare the **median of ten launch-to-echo times** with the local target of **under 1 s**. The ordinary desktop smoke reports a single first frame, which can precede usable input.

## Typing and idle cost

[Stress](../tests/stress.py) opens one set of three tabs and then adds 20 background sets. Each set has a 100 KiB text buffer, a live shell that printed 1,000 lines and a chat with an unsent draft. Before timing and again after the idle sample, an independent read-only connection [checks every conversation](../tests/stress_history.py) for one distinct prompt and 99 ordered offline replies. No inference or WebView runs. Keep earlier draft-only measurements separate.

At each session count, the test visits BloodEdit, Terminal and the chat composer in turn. Each runs both 100-key passes with the sidebar expanded, then hidden, then visible with all groups collapsed. Outside the timer, the test checks the saved session list, active tab, caret, selection anchor and sidebar state. It recalibrates the glyph pixels for each layout, including the left edge of the window when the sidebar is hidden. Warm-up and accumulated edits can affect comparisons in this fixed order.

| Output | How to interpret it |
| --- | --- |
| Visible echo on X11 | [XTest](../tests/x11_echo.py) sends 50 pairs of `x` and Backspace. A persistent connection polls a small calibrated region with `XGetImage` for the expected glyph pixels. The 95th sorted sample out of 100 must be **under 50 ms** in both chat and editor at each session count. Report terminal echo separately. |
| Full-screen comparison | A second 100-key pass includes spawning xdotool, reading the Xvfb screen and comparing the content area. Use it for continuity with the older driver. An unrelated redraw can satisfy its change threshold. |
| Desktop growth | Compare the desktop's proportional set size (PSS) from `/proc/PID/smaps_rollup` after 60 s idle in each workload. The target is **at most 128 MiB** of additional PSS. |
| Idle CPU | Over the next 60 s, divide the change in user and system ticks from `/proc/PID/stat` by ticks per second and wall time. The desktop target is **under 1% of one core** in each workload. The second PSS reading is at the end of this interval. |

[Process accounting](../tests/desktop.py) reports the desktop separately. Host totals include the Node relay, native BloodCode server, PTY shells and any live provider processes, wrappers and log copies. Xvfb and the test driver are outside both groups. The stress run requires the original server and the same process IDs, start times and groups at both ends of each CPU interval. If the process tree changes or a reading is unavailable, check access to `/proc` and rerun on an idle host. A process that starts and exits entirely between the samples can escape detection.

[Thread diagnostics](../tests/thread_usage.py) bracket the same interval. They match desktop threads by ID and start time under `/proc/PID/task`, report unmatched or unreadable entries and show the main thread and busiest workers. CPU uses scheduled time from `schedstat` when available, otherwise user and system ticks from each thread's `stat`. The two snapshots can miss short-lived threads. Use the process total for the budget.

The host can release an idle Codex process 20 seconds after the last activity for a clean, text-only BloodOS device turn with a resumable provider thread. Tools, approvals, failures, child agents, pending work or uncertain state keep the normal 30-minute idle policy. The provider count can drop during settling while all chats and PTYs stay open. Report the measured process count with host PSS and CPU. A live provider may use different resources from the offline fixture.

### Local sidebar measurements

On 2026-12-31, one complete stress run used release binary `670b5069` (SHA-256 prefix), host `33d56af`, Xvfb and lavapipe on a Ryzen 5 5600GT with 61.6 GiB RAM and Linux 7.0.0-48-generic x86-64. The table gives p95 visible echo in milliseconds. Terminal includes a round trip through the local shell.

| Sessions | Sidebar | Composer | BloodEdit | Terminal |
| ---: | --- | ---: | ---: | ---: |
| 3 | Expanded | 14.43 | 17.41 | 37.91 |
| 3 | Hidden | 13.94 | 17.19 | 39.69 |
| 3 | Collapsed | 14.35 | 17.00 | 37.73 |
| 63 | Expanded | 15.10 | 17.67 | 38.61 |
| 63 | Hidden | 13.90 | 17.28 | 40.14 |
| 63 | Collapsed | 14.30 | 16.97 | 37.94 |

The separate full-screen comparison recorded p95 values of 31.4–35.7 ms in chat, 32.5–40.5 ms in BloodEdit and 64.8–67.9 ms in Terminal. Use the calibrated glyph measurements above for the local typing target.

With BloodEdit active and the sidebar expanded, desktop PSS grew from 169.9 to 203.0 MiB (+33.1 MiB). Idle CPU was 0.40% and 0.38% of one core respectively. The host used 105.0 MiB and 0.13% across four processes at three sessions, then 131.7 MiB and 0.15% across 24 processes at 63 sessions.

### Hardware GPU on private X11

On 2026-12-31, release `780a1300` with host `33d56af` ran the same workload on the same machine. The Vulkan loader recorded an NVIDIA GeForce RTX 5090 with driver 595.112.07. Xvfb reported 0.00 Hz. These are p95 X11 echo times in milliseconds. Each renderer had one run on a different build, so the difference cannot be attributed to the GPU alone.

| Sessions | Sidebar | Composer | BloodEdit | Terminal |
| ---: | --- | ---: | ---: | ---: |
| 3 | Expanded | 6.65 | 6.63 | 18.67 |
| 3 | Hidden | 6.61 | 6.35 | 19.01 |
| 3 | Collapsed | 6.70 | 6.59 | 18.45 |
| 63 | Expanded | 7.43 | 7.05 | 19.98 |
| 63 | Hidden | 6.62 | 6.10 | 18.69 |
| 63 | Collapsed | 6.93 | 6.66 | 19.18 |

The separate full-screen comparison recorded p95 values of 30.0–31.8 ms in chat, 29.3–30.7 ms in BloodEdit and 42.9–45.9 ms in Terminal.

Desktop PSS was 201.9 MiB at three sessions and 234.1 MiB at 63, a 32.3 MiB increase measured before rounding. **Both idle samples missed the target of under 1% of one core.** The desktop used 1.03% and 1.05% respectively. The host used 107.0 MiB across four processes and 132.8 MiB across 24 processes, with 0.13% CPU in both intervals.

### Idle CPU by thread

Build `4de3b4f6` stopped querying the display scale for one-pixel borders on every idle turn. With BloodEdit focused, each of the last 39 complete idle intervals in the X11 traces included 18 synchronous requests on `780a1300` and 12 on `4de3b4f6`. The idle poll timeout stayed at 100 ms.

A three-session probe skipped the typing passes and allowed 60 seconds to settle. On the RTX 5090, the first 60-second interval on `780a1300` recorded 1.00% of one core for the desktop, including 0.388% on the main thread. A second interval overlapped other probes. Two intervals on `4de3b4f6` recorded 0.98% and 0.95%, including 0.324% and 0.319% on the main thread.

With lavapipe, `780a1300` used 0.38% and 0.42% in two intervals, almost entirely on the main thread. On the RTX 5090 a worker accounted for over half the desktop CPU time. In a separate probe, a stack trace showed a worker scheduled about 98 times per second waiting inside the NVIDIA driver. Thread names alone cannot identify the driver.

One full stress run on `4de3b4f6` used the same host, RTX 5090 driver and private X11 display setup. Each 60-second sample matched all seven desktop threads. CPU percentages refer to one core.

| Sessions | Desktop CPU | Main thread | Busiest worker | Desktop PSS | Host CPU | Host PSS | Host processes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 0.98% | 0.320% | 0.580% | 201.8 MiB | 0.13% | 100.0 MiB | 4 |
| 63 | 0.97% | 0.326% | 0.577% | 234.2 MiB | 0.15% | 131.9 MiB | 24 |

Desktop PSS grew by 32.3 MiB before rounding. Across all layouts, the highest p95 visible echo was 7.17 ms in chat, 7.05 ms in BloodEdit and 19.81 ms in Terminal. Both idle samples narrowly met the target. Repeat the workload to measure run-to-run variation before attributing the CPU difference to the scale change.

### Scene costs

The [scene test](../desktop/src/perf_tests.blood) uses a fake shell and outline text. It measures routing and drawing before presentation, without X11, WebGPU or screen readback.

```sh
BLOODOS_SCENE_PROFILE=1 BLOOD_NO_VERDICT_CACHE=1 \
  scripts/blood test desktop --release --show-output -k 'typing workload' --timeout 120
```

Each cell gives **input / draw** time in microseconds on the same machine. The figures are the median of three release runs' p95 values, each over 100 keys after ten warm-up keys. The composer runs with an empty thread and again with 100 synthetic messages.

| Sessions | Sidebar | Empty thread | 100 messages | BloodEdit |
| ---: | --- | ---: | ---: | ---: |
| 3 | Expanded | 76 / 54 | 155 / 61 | 163 / 50 |
| 3 | Collapsed | 70 / 47 | 148 / 55 | 157 / 43 |
| 3 | Hidden | 40 / 20 | 122 / 27 | 133 / 16 |
| 63 | Expanded | 166 / 160 | 260 / 175 | 260 / 156 |
| 63 | Collapsed | 68 / 48 | 149 / 54 | 157 / 42 |
| 63 | Hidden | 41 / 20 | 122 / 27 | 131 / 16 |

With 63 sessions expanded, one earlier run using separate spacers and text keys measured 278 / 173 µs in BloodEdit. Indexed rows with built-in spacing measured 251–262 / 152–156 µs across the three runs. The p95 heap allocation count stayed at 146 per key. A single baseline run limits the comparison.

## Checkpoint writes

The [desktop](../desktop/src/recovery.blood) schedules an autosave 500 ms after an edit, with a two-second limit on deferral during continuous typing. The [recovery store](../desktop/src/device/recovery.c) keeps one copy of the last checkpoint in memory, up to 16 MiB. A change in size can temporarily require space for both copies. Before replacing an unchanged file, the UI thread reads it in full and compares it byte for byte with the saved copy.

On 2026-12-31, a local test on a Ryzen 5 5600GT with ext4 compared two versions of the C store. Both builds used GCC 15.2 with `-O2`. For each size, the test alternated between two buffers of equal length and interleaved the two builds. After four warm-up writes per build, it timed 30 calls each to `bos_device_recovery_write`, including file and directory sync.

| Checkpoint size | Median at `0190c34` | Median with byte comparison |
| --- | ---: | ---: |
| 1 MiB | 1.78 ms | 1.95 ms |
| 16 MiB | 11.27 ms | 15.36 ms |

These are warm storage timings. Measure input latency separately during autosave with large drafts, including on slower storage. The test excludes JSON encoding, rendering and input handling.

## Chat stream recovery

Run `scripts/test-desktop --chat-stream` on a release build. The private X11 desktop reopens a populated thread and streams an offline reply. The fixture repeats one append and withholds the last until after the [fallback snapshot](../host/README.md#state-and-trust). Check that the approval and run status recover, the composer retains its draft and the completed answer matches the provider's text exactly. Count prompts and decisions separately from subscription requests.

Count only the reopened thread's `chat.*` records on the [desktop–relay connection](spec.md#what-crosses-the-network). Count UTF-8 bytes including each newline, the duplicate and the delayed update. This excludes the first launch, other control traffic, provider traffic and SSH overhead.

On 2026-12-30 a local release build with host `33d56af` reopened a thread containing a 32 KiB answer. In one run the desktop sent 1,030 bytes in four requests and received 206,861 bytes in events and replies, including 67,067 bytes for the recovery snapshot. The received total varies with how many later changes the relay combines into one snapshot.

The 16 distinct reply updates used 36,723 bytes. Sending the full transcript at each of those steps would have used an estimated 815,202 bytes. This comparison counts each content update once and excludes the initial snapshot, approval and recovery. The [relay encoder benchmark](../host/test/chat.mjs) in `node host/test/run.mjs` uses a separate synthetic transcript without a desktop or transport.

## Browser lifecycle

Run `scripts/test-desktop --browser-lifecycle` for the short [Linux CI test](../tests/browser_lifecycle.py) of two cycles with one-second idle samples. To extend it, supply the number of cycles (2–240) and seconds per sample (1–60). For example, `scripts/test-desktop --browser-lifecycle 96 60` takes over eight hours with five one-minute samples per cycle, an initial baseline and time for opening and closing pages. Each run uses a local host, a loopback [import page](../tests/fixture/preview.html) and private X11. Record the arguments with the results in the printed evidence directory.

Each cycle opens the fixture with a fresh helper (cold), clicks **Import 3 contacts** and opens a second tab with the same helper (warm). Enter-to-paint starts just before xdotool submits the address and ends when a persistent GDK connection detects the fixture background at one pixel, polling every 5 ms. The cold run also times Enter to the visible response to the click. This upper bound on time to usable input includes the driver, click and screen polling. The desktop and host stay running and filesystem caches can be warm.

The test tiles the two tabs and checks that one still shows **Imported** while the other is ready for input. After the tiled sample it removes the split and tears off the first tab. It pauses the private [helper](../browser/README.md#shell-contract), moves the tab back and closes the empty window. The old X11 parent must stay hidden until the helper resumes, then disappear. Switching tabs must show both page states intact, with the same WebKit processes and just two requests for `/private` per cycle.

Closing the second tab must reveal the original **Imported** state and release the extra processes. Hidden views keep the helper alive. Its five-second idle timer starts after the last view is destroyed. The test allows up to 12 seconds per cleanup check for the observed processes to disappear from `/proc`, matching both PID and start time so reparented processes and zombies count as survivors.

The test measures PSS, idle CPU and process counts separately for the desktop, local host and helper tree. After the initial baseline, each cycle samples one page, two tabs with one hidden, both pages tiled, the surviving page and the desktop after helper exit. Client PSS combines desktop and helper memory. The test reports how much it changes when opening the second tab and when tiling. It also reports desktop and helper file descriptor counts and requires the desktop count to return to or below baseline after each cycle.

The [local baseline](#local-webkit-baseline) and [two-page measurements](#two-live-browser-pages) predate the window transfer check. The extra move and deliberate helper pause add time between idle samples, outside the startup and final close timers.

### Local WebKit baseline

On 2026-12-30 a release build with host `33d56af` passed `scripts/test-desktop --browser-lifecycle 10 2` on a Ryzen 5 5600GT with WebKitGTK 2.52.6, Xvfb and lavapipe. All ten cycles preserved the first page's **Imported** state.

| Measurement | Observed result |
| --- | --- |
| Median time from Enter | 678 ms to cold paint, 373 ms to warm paint and about 783 ms to a visible Import response on the cold page |
| WebKit helper tree | 8 processes with one page, 15 with two, 8 after closing the second and zero after the last close. Median time from the final close to exit was 5.18 s. |
| Desktop file descriptors | 22 before opening, 23 while browsing and 22 after each helper exit |
| Client PSS above the 147.4 MiB baseline | One page added 314.1 MiB in the first cycle and 223.7–224.3 MiB in later cycles. The residual was 0.4 MiB after each helper exit. Host PSS stayed at 60.3–60.5 MiB. |

With one page open, desktop and host CPU each stayed below 1% of one core and the helper tree reached 0.49%. After helper exit, desktop CPU reached 3.48% in one sample. These two-second intervals are too short to assess the 60-second CPU target.

### Two live browser pages

The [desktop](../desktop/src/main.blood) now positions each WebView using the scale reported by its window. In separate X11 traces, each layout had 39 complete idle intervals with the same 100 ms poll timeout. Build `a83173ac` issued 18 synchronous requests per interval with one page open, 18 with a second tab hidden and 24 with both pages tiled. Build `7bf167c1` issued 12 in all three layouts. Request counts alone cannot establish CPU savings.

Release `7bf167c1` with host `33d56af` passed `scripts/test-desktop --browser-lifecycle 2 60` on Xvfb. The Vulkan loader confirmed an RTX 5090 with driver 595.112.07 for the desktop. The test did not identify WebKit's renderer. Each row gives the client PSS change from the 187.2 MiB baseline and WebKit helper tree PSS at the end of a 60-second sample.

| Phase | Client change, cycle 1 | Client change, cycle 2 | Helper tree, cycle 1 | Helper tree, cycle 2 |
| --- | ---: | ---: | ---: | ---: |
| One page | +314.7 MiB | +227.0 MiB | 344.4 MiB | 250.4 MiB |
| Two tabs, one hidden | +457.5 MiB | +294.8 MiB | 492.8 MiB | 322.3 MiB |
| Both pages tiled | +455.1 MiB | +290.4 MiB | 490.1 MiB | 317.9 MiB |
| After helper exit | +2.6 MiB | +2.6 MiB | 0 MiB | 0 MiB |

The second tab added 142.8 MiB in the first cycle and 67.8 MiB in the second. These two observations cannot establish a fixed cost per tab. Idle CPU ranged from 0.95% to 0.98% of one core for the desktop, 0.05% to 0.15% for the running helper tree and 0.08% to 0.12% for the three host processes. Host PSS stayed at 69.9–70.1 MiB.

Within each cycle, all 15 processes in the helper tree retained their identities through tiling and tab switches. Closing the second tab left the original eight processes and the **Imported** state intact. All observed WebView processes exited within 5.3 seconds of the last close. Desktop file descriptors rose from 53 to 54 and returned to 53 each time.

### Live window transfers

Release `5e87c0da` with helper `af0b7709` passed `scripts/test-desktop --browser-lifecycle 4 2` on private Xvfb. Both pages kept their state and the same helper processes through each move. The fixture received eight requests for `/private` across four cycles. Desktop file descriptors returned to 53 after each cycle. The Vulkan loader confirmed an RTX 5090 for the desktop only. These two-second samples verify behavior without establishing an idle CPU baseline.

### Desktop memory after window transfers

On the same release with Xvfb and lavapipe, `scripts/test-desktop --browser-lifecycle 12 1` sampled desktop PSS before the first open and one second after the observed WebKit processes exited each cycle. A control run used a temporary copy of the test that skipped `round_trip(pid, w, both)`. Each run made 24 requests for `/private` and returned to 22 desktop file descriptors each cycle.

| Desktop PSS (MiB) | Before opening | Cycle 1 | Cycle 6 | Cycle 12 | Change from cycle 1 to 12 |
| --- | ---: | ---: | ---: | ---: | ---: |
| With window transfers | 128.0 | 191.7 | 234.4 | 237.8 | +46.1 |
| Control | 164.1 | 164.7 | 164.7 | 164.8 | +0.1 |

The starting values differed, so compare changes after the first cycle. The transfer run added 3.4 MiB over its last six cycles. The control also skipped window creation and teardown, menu interaction, the helper pause and the time those steps took. The [native window test](#native-window-lifecycle) isolates window moves without WebKit.

Release `ad39705c` repeated the 12-cycle transfer run on private Xvfb with lavapipe. Total desktop PSS was 164.3 MiB before opening, then 160.8 MiB after WebKit exited in cycle 1 and 164.5 MiB after cycle 12. Desktop file descriptors returned to the starting count of 22 every cycle. The fixture received 24 requests for `/private`. Shared pages affect these totals.

## Native window lifecycle

Run `scripts/test-desktop --window-lifecycle 20 30` to detach one unsaved BloodEdit tab and close its window 20 times. The [test](../tests/window_lifecycle.py) checks that the original session returns with its draft intact, the detached window disappears and the file stays unchanged until an explicit save. It waits 1.5 seconds after verifying the returned draft before sampling the desktop each cycle, then samples again after 30 more seconds idle.

The table gives desktop anonymous PSS in MiB (`Pss_Anon` in `/proc/PID/smaps_rollup`). Total PSS varies as other processes share library pages. The named `[heap]` mapping covers only part of the allocator's memory.

| Renderer | Release | Before first move | Cycle 1 | Cycle 12 | Cycle 20 | After 30 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| lavapipe | `cbf1cdec` | 64.6 | 90.1 | 135.9 | 136.3 | 136.3 |
| lavapipe | `ad39705c` | 64.4 | 90.0 | 136.0 | 136.4 | 61.8 |
| RTX 5090 | `cbf1cdec` | 61.3 | 72.3 | 96.6 | 97.0 | 97.0 |
| RTX 5090 | `ad39705c` | 61.2 | 72.1 | 95.8 | 96.6 | 64.0 |

Each row is one private Xvfb run with host `33d56af`. The two `ad39705c` runs overlapped on separate displays. The Vulkan loader confirmed the RTX 5090 with driver 595.112.07. Every return restored 30 threads and 22 descriptors on lavapipe or 7 threads and 53 descriptors on NVIDIA.

### When to return memory

In an instrumented chat run on `cbf1cdec`, an observer thread called `malloc_trim(0)` after six moves and two seconds idle. Anonymous PSS fell from 132.2 to 62.6 MiB while glibc reported 63.0 MiB in use before and after the call. It took 8.1 ms. Calling after each move in another run took 3.2–4.1 ms per call. These timings exclude UI response.

On glibc, `ad39705c` schedules one [synchronous trim](../desktop/src/main.blood) when the live window count drops. Hidden windows still count. Foreground actions routed through the desktop, resizes and further count changes restart a five-second delay. Reopening enough windows to reach the prior peak cancels the trim. Busy turns defer it. Other C libraries skip the call. The desktop leaves global allocator settings unchanged.

To check the cost of reopening, a private Xvfb test on lavapipe moved a chat 12 times per run with two seconds idle after each return. From mouse release it timed two events. First, a 170 × 45 pixel region matched the logo. Then Ctrl+A and Ctrl+C put an exact copy of the draft on the clipboard. Each comparison used medians for opens 2–12 and ran both orders against `cbf1cdec`.

With a 600 ms delay (`2bdd069e`), median paint took 4.2 and 14.3 ms longer. The five-second delay kept pages available for reuse between moves. Median paint was 1.0 ms faster with the baseline first and 5.1 ms slower with it second. All 48 draft checks in the five-second comparison passed, with median copy confirmation within 0.6 ms of baseline. Host load varied and timings include automation overhead.

### Typing during cleanup

On glibc Linux, run `scripts/test-desktop --trim-latency` for six pairs or append a count from 1 to 60. The launcher uses `cc` to build a temporary [observer](../tests/trim_observer.c) and preloads it only in the test client. [CI tests](../tests/test_trim_latency.py) check the observer protocol, sample selection, pair limits and statistics. The desktop timing run is opt-in.

The [probe](../tests/trim_latency.py) types `x` in BloodEdit under two conditions, alternating their order between pairs. In the control, the editor stays idle for five seconds before the keypress. In the other case, the probe detaches the unsaved editor, closes its window and types during cleanup. It checks the session ID, draft, caret and unchanged file before an explicit save.

Echo runs from XTest injection until `XGetImage` reads the calibrated glyph pixels. A pair counts only if injection and X server confirmation (`XSync`) both fall inside the main thread's `malloc_trim(0)` call and the probe sees the glyph after return. The probe allows two extra attempts per run.

In one private Xvfb run with lavapipe (LLVM 22.1.2) on release `478c14df` (SHA-256 prefix) and host `33d56af`, all six pairs qualified. Median echo was 14.635 ms at idle and 19.045 ms during cleanup. The median trim took 5.944 ms. Subtracting idle echo from cleanup echo **within each pair** gave a median increase of 4.294 ms and a maximum of 5.787 ms.

The idle control omits the window move, so the difference cannot isolate the cost of glibc cleanup. These deliberately timed samples measure X11 readback and cannot establish physical display latency or the [100-key p95](#typing-and-idle-cost). The NVIDIA run produced no samples. Vulkan device enumeration also failed without the observer and `nvidia-smi` reported a driver/library version mismatch.

## Remaining release measurements

Repeat on a physical display with a hardware GPU and record the actual refresh rate. For a [devbox](../README.md#use-a-devbox), repeat the saved-thread launches and workload over SSH at a measured 100 ms round trip. Report remote host processes separately from the local desktop and SSH relay. The remote median target is **under 3 s**. The private suites always use a local host, even if the caller has an SSH alias configured.

Repeat the Browser lifecycle measurements during a [full day of development](roadmap.md#c-qualify-a-public-linux-release) with real pages, window moves and suspend. Keep live streaming, long real conversations, remote reconnection and the final BloodEdit integration separate from these synthetic tests.

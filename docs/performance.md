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

Run the suites one at a time. Each prints a private evidence directory with results, screenshots and diagnostics. Record the CPU, RAM, display backend, renderer, refresh rate and any competing load alongside the source and host revisions. These commands create disposable checkouts, homes and local hosts. The client uses a 1200 × 780 window on a private Xvfb display with Mesa lavapipe. There is no physical display refresh or hardware GPU in this measurement.

## Launch

[Startup](../tests/startup.py) seeds one saved thread and draft with the offline provider, waits for the host to be ready and closes the desktop. It launches ten fresh client processes against the same running service. Every launch counts. The host, saved profile and filesystem caches are warm. A first installation or cold service start needs a separate series.

Timing starts immediately before launching `scripts/run`. The first timestamp records when the saved reply matches the seed image. The test types `x` into the restored composer and stops when the edited text is visible, including window discovery, X11 input and screen readback. It checks the saved text and caret independently, removes the character and verifies the same host and thread before proceeding. Compare the **median of ten launch-to-echo times** with the local target of **under 1 s**. The ordinary desktop smoke reports a single first frame, which can precede usable input.

## Typing and idle cost

[Stress](../tests/stress.py) opens one set of three tabs and then adds 20 background sets. Each set has a 100 KiB text buffer, a live shell that printed 1,000 lines and a chat with an unsent draft. Before timing and again after the idle sample, an independent read-only connection [checks every conversation](../tests/stress_history.py) for one distinct prompt and 99 ordered offline replies. No inference or WebView runs. Keep earlier draft-only measurements separate.

| Output | How to interpret it |
| --- | --- |
| Visible echo on X11 | [XTest](../tests/x11_echo.py) sends 50 pairs of `x` and Backspace. A persistent connection polls a small calibrated region with `XGetImage` for the expected glyph pixels. The 95th sorted sample out of 100 must be **under 50 ms** in both chat and editor at each session count. Report terminal echo separately. |
| Full-screen comparison | A second 100-key pass includes spawning xdotool, reading the Xvfb screen and comparing the content area. Use it for continuity with the older driver. An unrelated redraw can satisfy its change threshold. |
| Desktop growth | Compare the desktop's proportional set size (PSS) from `/proc/PID/smaps_rollup` after 60 s idle in each workload. The target is **at most 128 MiB** of additional PSS. |
| Idle CPU | Over the next 60 s, divide the change in user and system ticks from `/proc/PID/stat` by ticks per second and wall time. The desktop target is **under 1% of one core** in each workload. The second PSS reading is at the end of this interval. |

[Process accounting](../tests/desktop.py) reports the desktop separately. Host totals include the Node relay, native BloodCode server, PTY shells and any live provider processes, wrappers and log copies. Xvfb and the test driver are outside both groups. The stress run requires the original server and the same process IDs, start times and groups at both ends of each CPU interval. If the process tree changes or a reading is unavailable, check access to `/proc` and rerun on an idle host. A process that starts and exits entirely between the samples can escape detection.

The host can release an idle Codex process 20 seconds after the last activity for a clean, text-only BloodOS device turn with a resumable provider thread. Tools, approvals, failures, child agents, pending work or uncertain state keep the normal 30-minute idle policy. The provider count can drop during settling while all chats and PTYs stay open. Report the measured process count with host PSS and CPU. A live provider may use different resources from the offline fixture.

To isolate scene work during development, use the following command. This test uses a fake shell and outline text, so its microseconds and allocation counts describe routing and drawing before presentation.

```sh
BLOODOS_SCENE_PROFILE=1 BLOOD_NO_VERDICT_CACHE=1 \
  scripts/blood test desktop --release --show-output -k 'typing workload' --timeout 120
```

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

Run `scripts/test-desktop --browser-lifecycle` for the short [Linux CI test](../tests/browser_lifecycle.py) of two cycles with one-second idle samples. To extend it, supply the number of cycles (2–240) and seconds per sample (1–60). For example, `scripts/test-desktop --browser-lifecycle 160 60` takes over eight hours with three one-minute samples per cycle in the same desktop. Both runs use a local host, a loopback [import page](../tests/fixture/preview.html) and the private software display. Record the arguments with the results in the printed evidence directory.

Each cycle opens the fixture with a fresh helper (cold), clicks **Import 3 contacts** and opens a second tab with the same helper (warm). Enter-to-paint starts just before xdotool submits the address and ends when a persistent GDK connection detects the fixture background at one pixel, polling every 5 ms. The cold run also times Enter to the visible response to the click. This upper bound on time to usable input includes the driver, click and screen polling. The desktop and host stay running and filesystem caches can be warm.

Closing the second tab must reveal the original **Imported** state and release the extra WebKit processes. Hidden views keep the [helper](../browser/README.md#shell-contract) alive. Its five-second idle timer starts after the last view is destroyed. The test allows up to 12 seconds per cleanup check for the observed processes to disappear from `/proc`, matching both PID and start time so reparented processes and zombies count as survivors.

Compare PSS, idle CPU and process counts separately for the desktop, local host and helper tree before the first open, with one page, after closing its peer and after the helper exits. The client PSS delta combines desktop and helper memory relative to the initial baseline. The test reports file descriptor counts for the desktop and helper tree and requires the desktop count to return to or below baseline after each cycle.

### Local WebKit baseline

On 2026-12-30 a release build with host `33d56af` passed `scripts/test-desktop --browser-lifecycle 10 2` on a Ryzen 5 5600GT with WebKitGTK 2.52.6, Xvfb and lavapipe. All ten cycles preserved the first page's **Imported** state.

| Measurement | Observed result |
| --- | --- |
| Median time from Enter | 678 ms to cold paint, 373 ms to warm paint and about 783 ms to a visible Import response on the cold page |
| WebKit helper tree | 8 processes with one page, 15 with two, 8 after closing the second and zero after the last close. Median time from the final close to exit was 5.18 s. |
| Desktop file descriptors | 22 before opening, 23 while browsing and 22 after each helper exit |
| Client PSS above the 147.4 MiB baseline | One page added 314.1 MiB in the first cycle and 223.7–224.3 MiB in later cycles. The residual was 0.4 MiB after each helper exit. Host PSS stayed at 60.3–60.5 MiB. |

With one page open, desktop and host CPU each stayed below 1% of one core and the helper tree reached 0.49%. After helper exit, desktop CPU reached 3.48% in one sample. These two-second intervals are too short to assess the 60-second CPU target.

## Remaining release measurements

Repeat with a hardware GPU and record the actual display refresh rate. For a [devbox](../README.md#use-a-devbox), repeat the saved-thread launches and workload over SSH at a measured 100 ms round trip. Report remote host processes separately from the local desktop and SSH relay. The remote median target is **under 3 s**. The private suites always use a local host, even if the caller has an SSH alias configured.

Repeat the Browser lifecycle measurements during a [full day of development](roadmap.md#c-qualify-a-public-linux-release) with real pages, window moves and suspend. Keep live streaming, long real conversations, remote reconnection and the final BloodEdit integration separate from these synthetic tests.

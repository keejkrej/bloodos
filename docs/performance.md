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

## Remaining release measurements

Repeat with a hardware GPU and record the actual display refresh rate. For a [devbox](../README.md#use-a-devbox), repeat the saved-thread launches and workload over SSH at a measured 100 ms round trip. Report remote host processes separately from the local desktop and SSH relay. The remote median target is **under 3 s**. The private suites always use a local host, even if the caller has an SSH alias configured.

Measure WebView startup, incremental PSS and idle CPU before opening the fixture page, while open and after closing. Keep live streaming, long real conversations, remote reconnection and the final BloodEdit integration separate from these synthetic tests.

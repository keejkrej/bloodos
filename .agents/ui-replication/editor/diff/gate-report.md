# BloodEdit source view

The target is OpenCode Rune at 32db84ebf43ebc1ff76cfed6befc461e0f50f9cd. The comparison covers file styles. The editor keeps its own editing actions and Find behavior.

Gate 0 and gate 7 are blocked for all rows. There is no matching live source-view target or static capture. Gates 1–6 remain open, with known differences in ledger.yaml. No deviations are assumed approved.

The 720 × 420 dark source candidate has eight representative layout entries. Pixel inspection of the native X11 capture placed the first header glyph at x 20, button ink centers at x 658 and 694, the focused first row at y 44–67, the first number ending at x 39, and code starting at x 55. The next number starts 24 px below the first. These agree with the source-derived geometry within one pixel. The grounds were #151515 and #fcfcfc.

The isolated Blood 0.0.20 package passed check, build, and all ten tests in desktop/src/editor/buffer_tests.blood. Xvfb exercised typing, selection, Find, scrolling and reload confirmation. The transient candidate captures under /tmp/bloodos-edit.DzFmYWzp/ include init.png, select.png, find.png, scroll.png, narrow.png, narrow-find.png, and narrow-confirm.png, with light- variants. Narrow frames are 350 × 420. The reference diff screenshot is /tmp/oc-preview.png. These are diagnostic captures only.

Find diagnostics used packages/desktop/crates/opencode-ui/src/find_bar.rs. The overlay measured 240 × 28 at (472, 52) in a 720 × 420 editor, with 8 px above and to the right. It did not move the first row. The focused field retained its 1 px outline after pressing Shift+Enter to jump from line 13 to 10 and clicking Next to return to 13. See previous.png, next.png and light-find.png. Both themes used the same layout. The app shows line coordinates instead of a match ordinal.

Across eight final Xvfb captures, exact #a2bcff and #7698fd focus pixels bounded x 472..711 or 102..341 and y 52..79. The floating row uses 8 pt between groups and 6 pt between magnifier and input. Repeated Find re-open after a resize was tested at both theme settings.

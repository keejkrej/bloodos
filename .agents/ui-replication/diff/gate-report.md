# Native shell comparison

The source is OpenCode desktop at 32db84ebf43ebc1ff76cfed6befc461e0f50f9cd. The official hero images linked in uncertainties.md show a conversation with horizontal tabs. The vertical geometry comes from the desktop source. No matched upstream vertical image or identical dataset was available, so gates 0 and 7 remain blocked. Gates 1–6 have partial coverage. This report makes no pixel parity claim.

The native scene checks in desktop/src/shell_tests.blood measure the first action at (11, 50) with size 226 × 28, the frame at (248, 8) with size 1024 × 804 and a 48 pt heading at 1280 × 820. The 240 pt navigation area includes a 3 pt resize target. Both tiling orientations have a separate check that compares the rendered page box to the WebView geometry.

Dark and light samples at 1280 × 820 used 1× and 2× raster scales. Along y = 250 pt the only border pixel was x = 248 or 496 respectively. The border read #303030 in dark mode and #dcdcdc in light mode. The next pixel was #161616 or #ffffff. The address focus contour at x = 480 pt covered y = 62 px at 1× and 124–125 px at 2×. The next row was the field fill. The panel outline stays one physical pixel while the focus contour stays one logical point.

X11 testing in both themes exercised the composer, command palette, address focus and fullscreen. The unmodified F11 key on the test X server is keycode 95. It changed 1200 × 780 to 1280 × 1024 and back. The temporary diagnostics are in /tmp/bos-styles.YX8vNb/ and include home, address, palette, split and fullscreen samples. Static imagery and the separate reference checkout are excluded from the repository. See chat and editor for component-specific checks.

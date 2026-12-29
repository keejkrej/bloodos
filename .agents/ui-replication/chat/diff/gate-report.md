# Chat verification

The reference is [OpenCode desktop](https://github.com/anomalyco/opencode/tree/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop). Geometry comes from the Rust style, composer, draft and timeline modules and the dark app hero.

Native X11 checks exercised Ctrl+N, two lines separated by Shift+Enter, Enter to submit, a tool response, a heading, and click focus in both themes. A local fixture recorded a single request preserving the newline. The six native captures use a 960 × 620 window. The submitted draft and replies are test data. Pixel sampling confirmed the dark surface at #242424 with disabled submit at #6d6d6d and the light surface at #ffffff with disabled submit at #a7a7a7.

Source and behavior checks cover the dimensions in the ledger and the unit tests in desktop/src/chat.blood. Full visual parity remains unverified. A matched reference viewport for the interactive captures was unavailable. The remaining differences and evidence limits are in ledger.yaml and uncertainties.md.

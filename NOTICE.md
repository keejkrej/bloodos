# BloodOS notices

The [MIT license](LICENSE) applies to original BloodOS contributions. Third-party files, software fetched at build time and components of the Linux bundle retain their own terms.

- The desktop adapts parts of [OpenCode](https://github.com/anomalyco/opencode/tree/32db84ebf43ebc1ff76cfed6befc461e0f50f9cd/packages/desktop). Its MIT license is in `desktop/licenses/OpenCode.txt` in the source tree and `licenses/OpenCode.txt` in the bundle.
- The desktop event loop adapts [Blood 0.0.20’s `Runner.next`](https://github.com/anomalyco/blood/blob/aca318dd3399d2e5fd63f1c4ac201eb34419c615/pkg/ui/app/runner.blood#L2638-L2722). Anomaly’s MIT license is in `desktop/licenses/Blood.txt` in the source tree and `licenses/blood/LICENSE` in the bundle.
- The host integration builds a patched [BloodCode server](https://github.com/keejkrej/bloodcode/tree/33d56af1064ed472284f7f4a0ea2c297e6d8714f). BloodCode’s [upstream notice](https://github.com/keejkrej/bloodcode/blob/1cc0a2ef323e7c4daf3ecef4d979cfeec196e9db/NOTICE.md) credits portions derived from [T3 Code](https://github.com/pingdotgg/t3code), including the protocol and database schema. The T3 Code MIT license is in `host/licenses/T3Code.txt` in the source tree and `licenses/T3Code.txt` in the bundle. This notice covers those portions only. The pinned BloodCode revision contains no general license file. Keep the locally built archive private pending a redistribution review.
- Blood, wgpu-native, Inter and IBM Plex Mono ship with separate licenses and notices, listed in the [bundle guide](https://github.com/keejkrej/bloodos/blob/main/docs/toolchain-packaging.md#components-and-notices).

BloodOS is an independent project. Product names identify compatibility and provenance.

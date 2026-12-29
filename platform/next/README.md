# StremioBox image changes and experiments

[Project](../../README.md) · [Build guide](../../docs/building.md#next-release-candidate) · [Standby findings](../../docs/standby-and-apps.md)

This directory contains source changes dated 2026-10-13. Their result ships in the **r7** image as a verified repack (see [r7 changes](../../releases/r7-changes.json)); a full source build with these patches is still pending. Published r5/r6 inputs and downloads keep their original bytes.

`inputs.json` pins the base lock, new patches, signed app-store APKs and corresponding source archives. `tools/prepare_platform.py --next-release --store-apks ...` inserts 0018 immediately after 0001, applies 0019 to the staged product, and copies the verified APKs. The default preparation path still uses the published 17 ports.

| Change | Purpose |
| --- | --- |
| 0018, frameworks/native | Restore VT_AUTO before VT_ACTIVATE in ConsoleManagerThread destruction; replace VT_WAITACTIVE with at most 20 polls separated by 10 ms |
| 0019, product/stremiobox | Seed Flicky and Aurora Store once alongside Stremio; preserve installed apps, user updates and later removals |
| 0020, hardware/libaudio | 5.1 primary output encoded as an AC-3 bitstream on HDMI, for TVs that only accept stereo LPCM but pass Dolby to an optical soundbar. See [audio-ac3](audio-ac3/README.md) |
| 0021, product/stremio | Convert Stremio's millisecond audio/subtitle delay to mpv seconds; a 100 ms tweak no longer freezes the picture |
| 0022, product (after 0021) | `nuc-media-watch` (HDMI audio ELD watchdog, started after boot) and optional NuvioTV support: HDR adapter `libplayer-nuvio.so`, its coupling script `nuc-nuvio-hdr` and the opt-in `stremiobox-nuvio-setup`. See the [Nuvio guide](../../docs/nuvio.md) |
| 0024, external/stagefright-plugins | [Request 8 MiB for HEVC input](0024-codec-hevc-input-size.patch) so large frames fit in a single buffer. The [r10 decoder build and tests](../../tools/hevc/README.md) use this change. |

0020–0022 (dated 2026-10-20/22) ship in the **r8** and **r9** images as verified repacks (see [r8 changes](../../releases/r8-changes.json) and [r9 changes](../../releases/r9-changes.json)); they are not yet part of `inputs.json` or a full source build. [audio-ac3](audio-ac3/README.md) has the reproducible HAL build, the boot overlay used on the development NUC and the verification record.

## r10 preview

The [six r10 inputs](../../releases/r10-changes.json) include the rebuilt service, [Home 1.2](../../launcher/README.md), two [standby scripts](power-idle/README.md) and the [NuvioTV 1.2 adapter and installer](nuvio-hdr/README.md). These changes build on the r9 audio and display fixes. See the [repack instructions](../../docs/building.md#reproduce-r10-from-r9).

## Separate decoder experiment

[0023](0023-codec-va-frame-integrity.patch) can drop flagged frames, detect missing VA surfaces and clear pending work after a flush. Fourteen [simulated host cases](../../tools/video-probe/README.md) passed. This experiment remains outside the r10 image and the source preparation path. The repeated stripe was reproduced by splitting large input pictures. Port 0024 addresses that cause directly.

## Earlier device checks

The physical NUC uses an exact-build native hotfix equivalent to 0018, plus guarded boot overlays. The native source patch has not been compiled into a fresh public image. Short standby, HDMI reconnect, reboot and store UI checks passed; overnight standby and a full source-build/fresh-data installation remain pending. See `device-hotfix-verification.json` for sanitized verification metadata.

Store APKs remain external build inputs. Download the exact URLs in `inputs.json`, preserve signatures, verify bytes and SHA-256, and save them as `Flicky.apk` and `AuroraStore.apk`. Keep each pinned source archive and its GPL notices available with any binary redistribution. The development source bundle includes those archives; Git contains their references and hashes.

# Source preparation and builds

[Back to the project](../README.md) · [Platform ports](../platform/README.md) · [Launcher](../launcher/README.md)

## Assemble the published ISO without a source build

If you only want the installation ISO on your own computer, use the [native download helpers](installation.md#1-download-and-verify-without-python). Windows uses built-in PowerShell; Linux/macOS use shell tools. The guide also includes a tested 7-Zip alternative. None of these routes requires Python or an Android source checkout.

The source-build and Home-repack workflows below are different operations. They still use Python and other Android/Linux build tools. There is no verified Python-free full Android build.

## What this repository contains

The pinned source-preparation export, all 17 ports, the current product overlay, Home source, its signed prebuilt APK, boot animation, artwork and checksums. It is an overlay repository, not a mirror of the full Android source tree. Private signing keys, app data and workstation-specific deployment tools are excluded.

The r5 ISO was derived from the compiled r4 platform through a verified branding/launcher/app-seed delta. A clean full public build from this public repository has **not** been completed. The source lock contains 1,216 projects; the upstream `proprietary_` exclusion rule yields the embedded 1,215-project manifest and its exact recorded hash. The instructions below remain a preparation path for contributors, not a promise of an identical ISO.

## Host and storage

Use an x86_64 Linux host; development used Ubuntu 24.04 through WSL. A full Android checkout and build require hundreds of GB and considerable RAM. Keep source, output and temporary artifacts on a dedicated volume. A repository clone or ISO download does not need the full toolchain.

The product pins its own Clang/Rust revisions and limits kernel jobs to four. Mesa host wheel versions and hashes are recorded in [mesa-requirements.lock](../platform/host/mesa-requirements.lock); Python 3.12 matches those wheels. Nested Ninja was limited to two workers during the original build. A new host must also satisfy the upstream project's Linux build dependencies and legacy ncurses ABI requirements.

## Initialize the pinned source export

Install Google's Repo tool and the upstream Android build prerequisites. Keep the original manifest repository as the origin because the exported `github` remote uses a relative URL. Replace the example absolute paths with your own locations:

```sh
export STREMIOBOX_REPO=/absolute/path/to/StremioBox
mkdir -p /absolute/path/to/android-source
cd /absolute/path/to/android-source
repo init -u https://github.com/los-tv-x86/lineage_bass_android.git \
  -b 68ee2f807dff9bcde3901acd874c51f288d630ec
cp "$STREMIOBOX_REPO/platform/manifest.xml" .repo/manifests/stremiobox-r5.xml
repo init -m stremiobox-r5.xml
repo sync -c -j4
```

The public export includes upstream projects beyond this target. Do not silently prune or update projects and then describe the result as the original locked build.

## Verify and apply the overlay

Obtain the original signed **Stremio TV 1.10.4 x86_64 APK** from Stremio's official distribution. The product's app-seed contract requires SHA-256:

```text
3a9f86646ba18f4f11073dfbb01e10b1d4019e78d89ba58ec3de79f36f6cfc8c
```

A different APK requires reviewing both app seeding and the player compatibility guard; do not just change the hash.

```sh
python3 "$STREMIOBOX_REPO/tools/prepare_platform.py" \
  --source "$PWD" --stremio-apk /absolute/path/to/stremio.apk
# The first run checks and previews. Apply only to a fresh locked checkout:
python3 "$STREMIOBOX_REPO/tools/prepare_platform.py" \
  --source "$PWD" --stremio-apk /absolute/path/to/stremio.apk --apply
```

The helper validates all exported project revisions and patch hashes, rejects local changes in projects being patched, checks the APK, applies ports in order and copies the product to `device/local/nuc10_tv`. It rolls back its own patch applications if preparation fails. It does not resync repositories, install host packages or erase disks.

To test the [r10 HEVC input buffer change](../tools/hevc/README.md), add `--hevc-input-buffer` to the preview and apply commands above. This adds port 0024 after the two published codec ports. It leaves the original input lock and the default build unchanged. The linked guide also covers building the service on its own and repacking an r9 image.

## Additional pinned inputs

[input-lock.json](../platform/input-lock.json) records SOF 2025.12.2, installer assets and public firmware/ID data. Fetch and verify them before building, preserving their notices. Their upstream integration and vendor layout must match the target; the public preparation helper does not download or wire these host/vendor inputs automatically.

Install Mesa's locked Python tools in a host venv with `pip install --require-hashes -r .../mesa-requirements.lock` using Python 3.12. Keep nested build parallelism bounded on low-memory hosts. Prepare `OUT_DIR/nuc-source-manifest.xml` from `repo manifest -r` before Soong runs, and compare its project revisions to the pinned export; port 0015 makes the build sandbox consume that pre-generated file.

## Build entry point

After host tools, firmware and installer inputs have been configured, the product entry is:

```sh
export OUT_DIR=/absolute/path/to/android-out
export SKIP_AG_DOWNLOADS=true
export NINJA_HIGHMEM_NUM_JOBS=1
export NUC_BUILD_LOW_MEMORY=1
export BUILD_USERNAME=stremiobox-builder
export BUILD_HOSTNAME=stremiobox-build
mkdir -p "$OUT_DIR"
source build/envsetup.sh
lunch lineage_nuc10_tv bp4a userdebug
repo manifest -r -o "$OUT_DIR/nuc-source-manifest.xml"
m -j4 iso_img
```

The lunch form above is the one used by the original pinned builder. This public entry point has not been rerun as a clean build with all host/vendor prerequisites. Record your output hashes and run the [validation matrix](testing.md) before distributing a new revision.

## Signing and reproducibility

The original product prebuilt is Home 1.1 for r6 through r9. The r10 input is [Home 1.2](../platform/next/home/StremioBoxHome-1.2.apk). The private Home release key is deliberately excluded. Rebuilding Home with your own key is suitable for a fork, but does not produce an in-place signature-compatible update to the official prebuilt. Android itself remains an unofficial userdebug image; there is no production verified-boot or OTA signing service here.

A release source bundle contains this selected public tree and notices. It is not the old workstation backup and cannot reproduce private migration steps. The [roadmap](roadmap.md) tracks a complete clean source build, additional license inventory and installer validation. The exported/embedded manifest relationship has already been [verified](../releases/manifest-verification.json).

## Reproduce the English Home delta from r5

The public r6 repack helper was exercised against the verified r5 ISO. On a Linux host with root/loop-mount access, install `erofs-utils`, `e2fsprogs` and `xorriso`. Keep at least 24 GiB free for temporary image data and 4 GiB for the output. The temporary workspace is released when the operation completes.

```sh
sudo python3 tools/repack_home.py \
  --base-iso /absolute/path/StremioBox-Android16-r5-nuc10_tv.iso \
  --base-record releases/r5-image-verification.json \
  --home-apk platform/product/stremiobox/home/StremioBoxHome.apk \
  --home-sha256 088d354170bb5029dfcde96047115f8881893c47831379d7a398e9efb599d6ec \
  --output /absolute/path/StremioBox-Android16-r6-nuc10_tv.iso
```

The helper inventories every system entry, replaces only Home APK content while retaining its metadata, verifies the compressed result and replays the hybrid boot structures. It rejects an existing output image. Filesystem/container timestamps and tool versions can change the final ISO bytes, so this validates the controlled delta rather than promising an identical binary hash.

## Next-release candidate

The [candidate inputs](../platform/next/inputs.json) add console restoration patch 0018 after 0001 and apply store-seeding patch 0019 to a staged copy of the product. Published r5/r6 locks and the default preparation path remain unchanged. Use a **fresh locked checkout**; do not run this over a previously prepared product.

Download the two exact APK URLs in the candidate inputs and save them as `Flicky.apk` and `AuroraStore.apk` in a separate store-input directory. Keep the corresponding source archives and their notices for redistribution. The helper verifies APK sizes/hashes before changes and again after staging; it does not download apps or accept store terms.

```sh
python3 "$STREMIOBOX_REPO/tools/prepare_platform.py" \
  --source "$PWD" --stremio-apk /absolute/path/to/stremio.apk \
  --next-release --store-apks /absolute/path/to/store-apks
# Add --apply to prepare the verified candidate checkout.
```

Use the same build entry point and host/vendor prerequisites above. Native source compilation, fresh-data seeding and an overnight physical standby test are still required before publishing a new installation image. The existing-device boot overlay is specific to the verified development binary and is not distributed as a portable updater.

## Reproduce r10 from r9

The [r10 preview](https://github.com/zubSero/StremioBox/releases/tag/r10) is a verified repack. It changes four files and adds two. The [change list](../releases/r10-changes.json) pins each input. The [system comparison](../releases/r10-image-delta.json) records the resulting content and metadata.

For the shortest path, extract `StremioBox-r10-image-inputs.zip` to an empty directory and set `INPUTS` to that directory. Set `BASE` to the absolute path of the verified r9 ISO and `OUTPUT` to a new directory. Use Linux with the [repack prerequisites](#reproduce-the-english-home-delta-from-r5). Run from the repository root.

```sh
mkdir "$OUTPUT"
sudo python3 tools/repack_image.py \
  --base-iso "$BASE" --base-record releases/r9-image-verification.json \
  --changes releases/r10-changes.json --inputs "$INPUTS" \
  --output "$OUTPUT/StremioBox-Android16-r10-nuc10_tv.iso"
```

The repacker verifies each input and rejects any undeclared system change. Compare the resulting delta with the published one. Filesystem timestamps and local tool versions can affect the final ISO digest. Use the published parts when you need the exact release bytes.

### Build the six r10 inputs

Use a fresh input directory for this path. Build the [HEVC service](../tools/hevc/README.md#standalone-linux-build) in `WORK`. Set `ANDROID_NDK_HOME` to NDK r27c. The signed Home 1.2 APK in this tree is the exact release input. The [launcher guide](../launcher/README.md) explains how to build a fork with your own key.

```sh
mkdir "$INPUTS"
cp "$WORK/stage/android.hardware.media.c2-ffmpeg-service" "$INPUTS/"
cp platform/next/home/StremioBoxHome-1.2.apk "$INPUTS/"
cp platform/next/power-idle/nuc-media-watch.sh "$INPUTS/nuc-media-watch"
cp platform/next/power-idle/nuc-idle-watch.sh "$INPUTS/nuc-idle-watch"
cp platform/next/nuvio-hdr/install-nuvio-hdr.sh "$INPUTS/nuc-nuvio-hdr"
(
  cd platform/next/nuvio-hdr
  "$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin/x86_64-linux-android35-clang" \
    -shared -std=gnu11 -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden \
    -Wl,-z,relro,-z,now -Wl,--no-undefined -Wl,-soname,libplayer.so \
    adapter.c stream-transfer.c -ldl -llog -landroid -lnativewindow -o "$INPUTS/libplayer-hdr12.so"
)
```

Use absolute paths for `INPUTS` and `WORK`. Run the repack command above after staging. The [boot record](../releases/r10-boot-validation.json) covers a clean virtual guest. The [NUC record](../releases/r10-hardware-validation.json) covers the decoder on an existing installation. Physical installer, long playback and HDMI mode checks remain separate.

## Reproduce r9 from r8

Same tool, with [r9-changes.json](../releases/r9-changes.json) and the r8 ISO and record as base. Inputs (in `StremioBox-r9-image-inputs.zip`): `audio.primary.x86.so` from `build.sh` with the current patch 0020, and `nuc-media-watch` from `platform/product/stremio` after patches 0021 and 0022.

```sh
sudo python3 tools/repack_image.py \
  --base-iso /absolute/path/StremioBox-Android16-r8-nuc10_tv.iso \
  --base-record releases/r8-image-verification.json \
  --changes releases/r9-changes.json \
  --inputs /absolute/path/r9-inputs \
  --output /absolute/path/StremioBox-Android16-r9-nuc10_tv.iso
```

## Reproduce r8 from r7

r8 uses the same tool with [r8-changes.json](../releases/r8-changes.json). Its eight inputs, all attached to the r8 release as `StremioBox-r8-image-inputs.zip`:

| Input | Source |
| --- | --- |
| `audio.primary.x86.so`, `audio_policy_configuration.xml` | [`platform/next/audio-ac3/build.sh`](../platform/next/audio-ac3/README.md#build) (patch 0020) |
| `libplayer.so` | Stremio bridge, `platform/product/stremio` with patch 0021 |
| `init.nuc-stremio.rc`, `nuc-media-watch`, `nuc-nuvio-hdr`, `stremiobox-nuvio-setup` | Files from `platform/product/stremio` after patches 0021 and 0022, copied unchanged |
| `libplayer-nuvio.so` | `nuvio-bridge.c` + `hdr-mpv-surface.c` from the same tree (module `libnuc_nuvio_adapter`) |

The two `.so` adapters in the release were built like the earlier bridge hotfixes, with a host compiler against Android link stubs; an in-tree build uses the `Android.bp` modules from patch 0022.

```sh
sudo python3 tools/repack_image.py \
  --base-iso /absolute/path/StremioBox-Android16-r7-nuc10_tv.iso \
  --base-record releases/r7-image-verification.json \
  --changes releases/r8-changes.json \
  --inputs /absolute/path/r8-inputs \
  --output /absolute/path/StremioBox-Android16-r8-nuc10_tv.iso
```

## Reproduce r7 from r6

r7 was produced with the generic [`repack_image.py`](../tools/repack_image.py), which applies a [declared change list](../releases/r7-changes.json) and fails if anything else in the system image differs. Each change states the path, the expected hash before (or `absent`) and the expected hash of the new file. Put the five inputs in one directory: `surfaceflinger` (attached to the r7 release; see the [device hotfix record](../platform/next/device-hotfix-verification.json)), `firstboot.sh` (the product first-boot script after patch 0019), `AuroraStore.apk`, `Flicky.apk` and `no-fingerprint.xml` (both attached to the release).

```sh
sudo python3 tools/repack_image.py \
  --base-iso /absolute/path/StremioBox-Android16-r6-nuc10_tv.iso \
  --base-record releases/r6-image-verification.json \
  --changes releases/r7-changes.json \
  --inputs /absolute/path/r7-inputs \
  --output /absolute/path/StremioBox-Android16-r7-nuc10_tv.iso
```

New files take their owner and SELinux label from the file named in `label_from`; replaced files keep their original metadata. As with the Home repack, compression and container timestamps can change the final ISO bytes; the recorded delta is the verifiable claim.

## Rescue kit

See [rescue system](rescue.md#build-it-yourself) for `tools/build_rescue.sh`.

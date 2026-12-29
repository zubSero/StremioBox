# HEVC input buffers on StremioBox

[Build guide](../../docs/building.md) · [Candidate patch](../../platform/next/0024-codec-hevc-input-size.patch) · [Device checks](#check-an-idle-test-box)

## Why a stripe reappears after a seek

On the NUC10i5FNH, Android assigned 1,048,576 bytes per input buffer to `c2.ffmpeg.hevc.decoder`. Without a codec recommendation or a larger client request, [CCodec falls back to 1 MiB for video](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/main/media/codec2/sfplugin/CCodec.cpp#1647). [FFmpeg's MediaCodec input loop](https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/mediacodecdec_common.c#L865-L925) fills the available buffer and submits each piece with the same timestamp. The [partial-frame flag](https://developer.android.com/reference/android/media/MediaCodec#BUFFER_FLAG_PARTIAL_FRAME) was absent on the tested path. A partial keyframe left a horizontal band of damaged pixels in dependent frames until a complete keyframe arrived.

In a local replay with the mpv libraries from Nuvio 1.2.0-beta.10 on Android 16, FFmpeg queued one picture as 1,048,576 + 1,048,576 + 178,839 bytes. With 8 MiB it queued all 2,275,991 bytes together. Across 62 timestamps the totals per timestamp stayed identical. The player queued 65 buffers in the first case and 62 in the second.

Port 0024 registers a constant 8 MiB input recommendation for HEVC only. It applies to every client of this decoder, including HD HEVC. It leaves AVC, the output surfaces and hardware selection alone. CCodec can still accept a larger client request. A picture over 8 MiB may still be split. For five input buffers the nominal extra capacity is 35 MiB. Check memory use on the target before shipping.

## Results on the original service

With the original decoder and the same 3832 × 1632 Main 10 video at 23.976 fps, a direct MediaCodec test compared every output timestamp with a software reference. Five selected groups showed a stripe in 327 of 327 frames at 1 MiB and zero at an explicit 8 MiB. Three control groups stayed clear in 165 of 165 frames at each size. These selected scenes cannot establish an episode-wide failure rate.

The standalone synthetic tests use local moving patterns without Dolby Vision. Each group has 36 frames. The table counts frames with a stripe. The last column forces 1 MiB chunks while keeping the allocation at 8 MiB.

| Initial picture | Default | Explicit 8 MiB | Explicit 8 MiB, split |
| ---: | ---: | ---: | ---: |
| 918,172 bytes | 0 | 0 | 0 |
| 1,746,074 bytes | 36 | 0 | 36 |
| 2,284,845 bytes | 36 | 0 | 36 |

These tests establish the effect of supplying complete pictures. A rebuilt service still needs a run in `patched` mode, playback with audio and subtitles, repeated seeking, memory checks and a reboot test. The published r9 image retains its original decoder.

## Build the service and stage an image delta

Prepare the locked tree and dependencies using the [Android build instructions](../../docs/building.md). Include `--hevc-input-buffer` in both the preview and apply commands. The helper adds 0024 after 0002 and 0016 and preserves the published lock. No store inputs are needed for this option. Use LF source files.

The first command below also works on a checkout containing just the patched project under `external/stagefright-plugins`. It checks the codec sources and makefiles. The second runs the Android build on the configured x86_64 Linux host. Set `OUT_DIR` and generate its pinned `nuc-source-manifest.xml` first. Use a new directory for `STAGE`.

```sh
python3 tools/hevc/build_service.py --source "$ANDROID_BUILD_TOP"
python3 tools/hevc/build_service.py --source "$ANDROID_BUILD_TOP" \
    --out-dir "$OUT_DIR" --stage "$STAGE"
```

The service build uses `lunch lineage_nuc10_tv bp4a userdebug` and `m -j4 android.hardware.media.c2-ffmpeg-service`. The stage contains the service and a proposed single-file change against r9. The original service SHA-256 is `cc15b3d9cc1126ca6d68cce4d12f5c5c7ff40c39ce5ee45b8c832f2d255235a6`. The r9 repack path preserves the existing HDMI and app changes. Use a new output directory and the Linux prerequisites in the [image repack guide](../../docs/building.md#reproduce-the-english-home-delta-from-r5).

```sh
mkdir "$IMAGE_DIR"
sudo python3 tools/repack_image.py \
    --base-iso "$R9_DIR/StremioBox-Android16-r9-nuc10_tv.iso" \
    --base-record releases/r9-image-verification.json \
    --changes "$STAGE/changes.json" --inputs "$STAGE" \
    --output "$IMAGE_DIR/StremioBox-Android16-r10-nuc10_tv.iso"
```

Review `image-verification.json` and `image-delta.json` before boot testing. A successful repack verifies only the offline file change. The candidate number in the staging record does not designate a published release.

## Check an idle test box

Run the following from the repository root with a JDK, Android platform 35, d8, adb, Python 3.10+ and FFmpeg with 10-bit libx265. Use a new work directory outside the repository. No film files, add-on credentials or network access are needed. The encoder must generate the three size categories. Exact byte counts can vary with its version.

```sh
set -eu
mkdir "$WORK"
python3 tools/hevc/make_test.py --output "$WORK/patterns"
jar="$ANDROID_SDK_ROOT/platforms/android-35/android.jar"
mkdir "$WORK/classes"
javac --release 8 -encoding UTF-8 -cp "$jar" -d "$WORK/classes" tools/hevc/*.java
d8 --min-api 33 --lib "$jar" --output "$WORK/HEVC-checks.zip" "$WORK/classes/"*.class
```

Select the target with `ANDROID_SERIAL` and use the ordinary Android shell user. The probes open a temporary decoder and an offscreen EGL surface. They do not install an application, display a window or change system settings. The test briefly uses decoder resources. Keep other playback stopped.

```sh
set -eu
mode=original   # change to patched for a build containing 0024
test "$(adb shell id -u | tr -d '\r')" = 2000
stage=$(adb shell mktemp -d /data/local/tmp/stripecheck.XXXXXX | tr -d '\r')
printf '%s\n' "$stage" | grep -Eq '^/data/local/tmp/stripecheck[.][a-zA-Z0-9]{6}$'
test "${#stage}" = 34
clear_stripe_test() {
    adb shell rm -f "$stage/HEVC-checks.zip" "$stage/pattern43.bin" "$stage/pattern37.bin" "$stage/pattern33.bin"
    adb shell rmdir "$stage"
}
trap clear_stripe_test EXIT
adb push "$WORK/HEVC-checks.zip" "$stage/HEVC-checks.zip"
adb shell chmod 444 "$stage/HEVC-checks.zip"
adb shell "CLASSPATH=$stage/HEVC-checks.zip timeout 25 app_process /system/bin BufferCheck $mode"
for q in 43 37 33
do
    adb push "$WORK/patterns/pattern$q.bin" "$stage/pattern$q.bin"
    for case_name in "$mode" explicit fragmented
    do
        adb shell "CLASSPATH=$stage/HEVC-checks.zip timeout 25 app_process /system/bin StripeCheck $stage/pattern$q.bin $case_name"
    done
done
```

- `original` requires the old default and reproduces both large-pattern failures.
- `patched` sends no size request. It expects at least 8 MiB for HEVC and no stripes.
- `explicit` requests 8 MiB directly and expects no stripes on either build.
- `fragmented` deliberately splits input and expects the fault to return for the two large keyframes.
- `measure` records observations without requiring a particular default or stripe count.

The capacity probe also verifies that a 12 MiB request still works and that AVC retains its original 1 MiB default. The image probe samples a 96 × 816 luminance grid. Histogram matching accounts for brightness differences. A row is affected when at least eight samples differ by 24 or more levels out of 255 even within a two-row vertical tolerance. A stripe requires 50 consecutive affected rows. These tests cover the decoder and GPU texture path before HDMI output.

# Offscreen HEVC Main10 probe

Use an idle test box running StremioBox Android 16. This program opens a
decoder and a GPU context, which compete for resources if a film is playing.
It uses an offscreen EGL pbuffer, makes no display mode changes and does not
launch or stop any app.

The probe asks `c2.ffmpeg.hevc.decoder` to output to a `SurfaceTexture`.
Each frame is acquired separately, drawn through its own texture transform
and sampled with GLES. CPU readback happens after this draw. The probe tests
the decoder and external texture path. It does not exercise libmpv, HDMI, TV
processing or HDR tone mapping. The input uses BT.709 and neutral chroma to
make the two expected brightness levels easy to distinguish.

## Generate a test file

Run in a work directory using FFmpeg with 10-bit libx265 support.
Use heights 1396, 1408 and 2160 for a cropped frame, an aligned control and
a full UHD frame respectively. Keep the 24 fps, 48-frame timing and filter
expression unchanged.

```sh
h=1396
ffmpeg -nostdin -hide_banner -loglevel error -f lavfi \
  -i "nullsrc=size=3840x${h}:rate=24,format=yuv420p10le,geq=lum='if(lt(mod(Y+N*13,128),64),240,800)':cb=512:cr=512" \
  -frames:v 48 -c:v libx265 -pix_fmt yuv420p10le -preset ultrafast \
  -x265-params 'pools=2:frame-threads=2:log-level=error:keyint=24:crf=12' \
  -color_range tv -colorspace bt709 -color_trc bt709 -color_primaries bt709 \
  -tag:v hvc1 "stripes-$h.mp4"
ffprobe -v error -show_entries stream=codec_name,profile,width,height,pix_fmt,nb_frames "stripes-$h.mp4"
```

## Build and run

Place Android SDK Build Tools on PATH and point `ANDROID_SDK_ROOT` at a
local SDK with platform 35. Run these commands from the same directory with
`VideoProbe.java` present. Select a single trusted test device in
`ANDROID_SERIAL`.

```sh
jar="$ANDROID_SDK_ROOT/platforms/android-35/android.jar"
mkdir -p classes
javac --release 8 -cp "$jar" -d classes VideoProbe.java
java -cp "classes:$jar" VideoProbe --self-test
d8 --min-api 33 --lib "$jar" --output probe.zip classes/VideoProbe*.class
remote=$(adb shell mktemp -d /data/local/tmp/video-probe.XXXXXX | tr -d '\r')
test -n "$remote" || exit 1
adb push probe.zip "stripes-$h.mp4" "$remote/"
adb shell chmod 444 "$remote/probe.zip"
adb shell "CLASSPATH=$remote/probe.zip app_process /system/bin VideoProbe $remote/stripes-$h.mp4"
```

The host-side self-test checks clean, shifted and damaged sample arrays.
On Android, check the device's codec logs for `hw device = vaapi`,
`use-drm-prime = 1` and the P010 pixel format change for this decoder
session. The HEVC Main10 file alone cannot prove which output path ran.

## Interpret results

The probe checks one column per eight pixels at full vertical resolution.
It skips two rows on either side of stripe boundaries. A sample is flagged
when green exceeds 90 on a dark stripe, falls below 155 on a bright stripe
or either red or blue deviates from green by more than 24 in RGBA8 output.
`worstY` counts rows from the top of the visible frame starting at zero.
`tail64` counts flagged samples in its last 64 rows. Corruption between
samples, small brightness shifts and subtler compression artefacts can pass.
Use the same file for each comparison. Widespread mismatches can indicate an
unexpected transform or colour conversion and should be investigated before
attributing the result to the decoder.

| Exit | Meaning |
|---|---|
| 0 | All 48 frames in order, output EOS and no sampled mismatch |
| 1 | Incorrect frame count or a sampled pixel mismatch |
| 2 | Setup, codec, timing, frame callback or GLES failure |
| 124 | 90-second watchdog fired |

This is a correctness test. Synchronous readback and analysis make its timing
unsuitable as a playback benchmark.

## Host regression test for patch 0023

On Linux with Python 3, Git and g++ with UBSan, run the following command
from the repository root. Supply the unmodified, pinned Android source tree.

```sh
python3 tools/video-probe/test-codec.py "$ANDROID_BUILD_TOP/external/stagefright-plugins"
```

The test checks the base decoder digest, copies the relevant files into a
temporary directory and applies patches 0002, 0016 and 0023 in order. It
compiles three modified methods, the input branch of `process()` and its
empty-work helper with simulated Codec2, FFmpeg and VA objects. The fourteen
cases cover normal input and output, rejected packets, end of stream,
backpressure, drain errors, flush, missing graphic blocks and three ways a
damaged frame can be flagged.
A full Android build and device validation are separate steps.

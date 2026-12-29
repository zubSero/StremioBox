// SPDX-License-Identifier: Apache-2.0
// Standalone input capacity check for Android 16 StremioBox. No application, network or file access.
import android.graphics.SurfaceTexture;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.os.Looper;
import android.view.Surface;
import java.nio.ByteBuffer;
import java.util.concurrent.TimeUnit;

public final class BufferCheck {
    private static final int MIB = 1024 * 1024;
    private static int check(String codecName, String mime, int width, int height, int requested)
            throws Exception {
        SurfaceTexture sink = new SurfaceTexture(false);
        sink.setDefaultBufferSize(width, height);
        Surface surface = new Surface(sink);
        MediaCodec codec = null;
        try {
            codec = MediaCodec.createByCodecName(codecName);
            MediaFormat f = MediaFormat.createVideoFormat(mime, width, height);
            if (requested > 0)
                f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, requested);
            if ("video/hevc".equals(mime)) {
                f.setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT2020);
                f.setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED);
                f.setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_ST2084);
            }
            codec.configure(f, surface, null, 0);
            codec.start();
            int idx = codec.dequeueInputBuffer(TimeUnit.SECONDS.toMicros(3));
            if (idx < 0)
                throw new IllegalStateException("input timeout " + idx);
            ByteBuffer input = codec.getInputBuffer(idx);
            if (input == null)
                throw new IllegalStateException("input unavailable");
            int cap = input.capacity();
            int advised = codec.getInputFormat().getInteger(MediaFormat.KEY_MAX_INPUT_SIZE, -1);
            System.out.println("SIZE mime=" + mime + " width=" + width + " height=" + height
                    + " request=" + requested + " format=" + advised + " capacity=" + cap);
            // No content is sent. Stop also returns any outstanding input index.
            codec.stop();
            if (advised < requested || cap < advised || cap <= 0)
                throw new IllegalStateException("capacity mismatch");
            return cap;
        } finally {
            if (codec != null)
                codec.release();
            surface.release();
            sink.release();
        }
    }
    public static void main(String[] args) {
        try {
            if (Looper.getMainLooper() == null)
                Looper.prepareMainLooper();
            String mode = args.length == 0 ? "measure" : args[args.length - 1];
            if (!mode.matches("measure|patched|original"))
                throw new IllegalArgumentException("mode");
            String hevc = "c2.ffmpeg.hevc.decoder";
            int uhd = check(hevc, "video/hevc", 3832, 1632, 0);
            int requested = check(hevc, "video/hevc", 3832, 1632, 8 * MIB);
            int more = check(hevc, "video/hevc", 3832, 1632, 12 * MIB);
            int hd = check(hevc, "video/hevc", 1920, 1080, 0);
            int avc = check("c2.ffmpeg.h264.decoder", "video/avc", 1920, 1080, 0);
            boolean ok = requested >= 8 * MIB && more >= 12 * MIB;
            if ("original".equals(mode))
                ok &= uhd == MIB && hd == MIB && avc == MIB;
            if ("patched".equals(mode))
                ok &= uhd >= 8 * MIB && hd >= 8 * MIB && avc == MIB;
            System.out.println("RESULT " + mode + " " + (ok ? "PASS" : "FAIL"));
            System.exit(ok ? 0 : 1);
        } catch (Throwable t) {
            t.printStackTrace(System.out);
            System.exit(2);
        }
    }
}

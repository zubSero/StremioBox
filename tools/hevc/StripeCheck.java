// SPDX-License-Identifier: MIT
// Offscreen Android 16 MediaCodec -> SurfaceTexture -> GLES diagnostic.
import static android.opengl.EGL14.*;
import static android.opengl.GLES20.*;

import android.graphics.SurfaceTexture;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLSurface;
import android.opengl.GLES11Ext;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.view.Surface;
import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.FileInputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.Arrays;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

/** Check the three local test inputs produced by prepare_check.py. No app, network or display needed. */
public final class StripeCheck {
    private static final int FRAMES = 36;
    private static final int MIB = 1024 * 1024;
    private static final int OES = GLES11Ext.GL_TEXTURE_EXTERNAL_OES;

    private static void require(boolean value, String message) {
        if (!value)
            throw new IllegalStateException(message);
    }

    private static void checkGL(String stage) {
        int error = glGetError();
        if (error != GL_NO_ERROR)
            throw new IllegalStateException(stage + " GL error " + error);
    }

    private static int shader(int type, String source) {
        int shader = glCreateShader(type);
        glShaderSource(shader, source);
        glCompileShader(shader);
        int[] status = new int[1];
        glGetShaderiv(shader, GL_COMPILE_STATUS, status, 0);
        require(status[0] != 0, glGetShaderInfoLog(shader));
        return shader;
    }

    private final Semaphore available = new Semaphore(0);
    private final HandlerThread callbacks = new HandlerThread("StripeCheck-frames");
    private EGLDisplay display = EGL_NO_DISPLAY;
    private EGLContext context = EGL_NO_CONTEXT;
    private EGLSurface pbuffer = EGL_NO_SURFACE;
    private SurfaceTexture texture;
    private Surface surface;
    private int columns, height, matrixLocation;
    private ByteBuffer pixels;
    private byte[] rgba;
    private final float[] matrix = new float[16];
    private FloatBuffer vertices;

    private void setup(int width, int videoHeight) {
        // Sample 96 columns and every second row, just like the software reference.
        columns = 96;
        height = videoHeight / 2;
        require(columns > 0 && columns <= 512 && height >= 128 && height <= 2160,
                "Unexpected test dimensions");
        rgba = new byte[columns * height * 4];
        pixels = ByteBuffer.allocateDirect(rgba.length);
        display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
        int[] version = new int[2];
        require(eglInitialize(display, version, 0, version, 1), "eglInitialize");
        int[] attrs = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
                EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_NONE};
        EGLConfig[] configs = new EGLConfig[1];
        int[] count = new int[1];
        require(eglChooseConfig(display, attrs, 0, configs, 0, 1, count, 0) && count[0] > 0,
                "eglChooseConfig");
        context = eglCreateContext(
                display, configs[0], EGL_NO_CONTEXT, new int[] {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE}, 0);
        require(!EGL_NO_CONTEXT.equals(context), "eglCreateContext");
        pbuffer = eglCreatePbufferSurface(
                display, configs[0], new int[] {EGL_WIDTH, columns, EGL_HEIGHT, height, EGL_NONE}, 0);
        require(!EGL_NO_SURFACE.equals(pbuffer), "eglCreatePbufferSurface");
        require(eglMakeCurrent(display, pbuffer, pbuffer, context), "eglMakeCurrent");
        System.out.println("GPU " + glGetString(GL_RENDERER) + " sampling=" + columns + "x" + height);
        int vs = shader(GL_VERTEX_SHADER,
                "attribute vec2 a; uniform mat4 m; varying highp vec2 uv;"
                        + "void main(){gl_Position=vec4(a,0.,1.);uv=(m*vec4(a*.5+.5,0.,1.)).xy;}");
        int fs = shader(GL_FRAGMENT_SHADER,
                "#extension GL_OES_EGL_image_external : require\n"
                        + "precision highp float; varying highp vec2 uv; uniform samplerExternalOES tex;"
                        + "void main(){gl_FragColor=texture2D(tex,uv);}");
        int program = glCreateProgram();
        glAttachShader(program, vs);
        glAttachShader(program, fs);
        glLinkProgram(program);
        glGetProgramiv(program, GL_LINK_STATUS, count, 0);
        require(count[0] != 0, glGetProgramInfoLog(program));
        glUseProgram(program);
        int pos = glGetAttribLocation(program, "a");
        matrixLocation = glGetUniformLocation(program, "m");
        glUniform1i(glGetUniformLocation(program, "tex"), 0);
        vertices = ByteBuffer.allocateDirect(32).order(ByteOrder.nativeOrder()).asFloatBuffer();
        vertices.put(new float[] {-1, -1, 1, -1, -1, 1, 1, 1}).rewind();
        glVertexAttribPointer(pos, 2, GL_FLOAT, false, 0, vertices);
        glEnableVertexAttribArray(pos);
        glViewport(0, 0, columns, height);
        int[] id = new int[1];
        glGenTextures(1, id, 0);
        glBindTexture(OES, id[0]);
        glTexParameteri(OES, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(OES, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        glTexParameteri(OES, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(OES, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        checkGL("initialization");
        callbacks.start();
        texture = new SurfaceTexture(id[0]);
        texture.setDefaultBufferSize(width, videoHeight);
        texture.setOnFrameAvailableListener(t -> available.release(), new Handler(callbacks.getLooper()));
        surface = new Surface(texture);
    }

    private void grab() throws InterruptedException {
        texture.updateTexImage();
        texture.getTransformMatrix(matrix);
        glUniformMatrix4fv(matrixLocation, 1, false, matrix, 0);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        pixels.clear();
        glReadPixels(0, 0, columns, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
        checkGL("readback");
        pixels.rewind();
        pixels.get(rgba);
    }

    private void run(ByteBuffer data, byte[][] refs, int pieces, String mode) throws Exception {
        int n = data.getInt();
        int width = data.getInt(), vh = data.getInt();
        final int h = 816;
        require(n == FRAMES && width == 3832 && vh == 1632, "bad clip");
        int header = data.getInt();
        require(header > 16 && header < 8192 && data.remaining() >= header, "parameter sets");
        byte[] csd = new byte[header];
        data.get(csd);
        int[] starts = new int[n], lengths = new int[n], pts = new int[n];
        int maxSize = 0;
        for (int i = 0; i < n; ++i) {
            pts[i] = data.getInt();
            int len = lengths[i] = data.getInt();
            require(pts[i] >= 0 && pts[i] < 9000 && len >= 6 && len <= data.remaining() && len < 4194304,
                    "bad packet");
            starts[i] = data.position();
            data.position(starts[i] + len);
            maxSize = Math.max(maxSize, len);
        }
        require(!data.hasRemaining(), "unexpected tail");
        require(lengths[0] == maxSize && (maxSize + MIB - 1) / MIB == pieces, "unexpected size class");
        for (int i = 1; i < n; i++) require(lengths[i] < MIB, "oversize inter frame");
        int[] ordered = pts.clone();
        Arrays.sort(ordered);
        MediaCodec codec = null;
        try {
            setup(width, vh);
            require(columns == 96 && height == h, "sample size");
            MediaFormat f = MediaFormat.createVideoFormat("video/hevc", width, vh);
            f.setByteBuffer("csd-0", ByteBuffer.wrap(csd));
            f.setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT2020);
            f.setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_ST2084);
            f.setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED);
            final boolean forceSplit = mode.equals("fragmented");
            final boolean requestLarge = mode.equals("explicit") || forceSplit;
            int capacity = -1;
            if (requestLarge)
                f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 8 * MIB);
            f.setFloat(MediaFormat.KEY_FRAME_RATE, 24000f / 1001f);
            codec = MediaCodec.createByCodecName("c2.ffmpeg.hevc.decoder");
            System.out.println("DIRECT " + codec.getName() + " frames=" + n + " max=" + maxSize);
            codec.configure(f, surface, null, 0);
            codec.start();
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            int in = 0, out = 0, sendOffset = 0, fragments = 0;
            boolean eosIn = false, eosOut = false;
            long start = System.nanoTime();
            int stripes = 0, longest = 0;
            while (!eosOut && (System.nanoTime() - start) < TimeUnit.SECONDS.toNanos(18)) {
                if (!eosIn) {
                    int i = codec.dequeueInputBuffer(2000);
                    if (i >= 0) {
                        if (in == n) {
                            codec.queueInputBuffer(i, 0, 0, (ordered[n - 1] + 42) * 1000L,
                                    MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                            eosIn = true;
                        } else {
                            ByteBuffer packet = data.duplicate();
                            ByteBuffer dest = codec.getInputBuffer(i);
                            require(dest != null, "input unavailable");
                            dest.clear();
                            if (capacity < 0) {
                                capacity = dest.capacity();
                                System.out.println("INPUT capacity=" + capacity + " explicit=" + requestLarge
                                        + " advertised="
                                        + codec.getInputFormat().getInteger("max-input-size", -1));
                            }
                            require(dest.capacity() == capacity, "buffer size changed");
                            require(dest.remaining() > 0, "empty buffer");
                            if (requestLarge)
                                require(dest.remaining() >= maxSize, "inadequate capacity");
                            // Hold the actual allocation constant and vary only the input boundaries.
                            int limit = forceSplit ? Math.min(MIB, dest.remaining()) : dest.remaining();
                            int len = Math.min(limit, lengths[in] - sendOffset);
                            packet.position(starts[in] + sendOffset);
                            packet.limit(starts[in] + sendOffset + len);
                            dest.put(packet);
                            // Same timestamp and flags as the FFmpeg MediaCodec input loop.
                            codec.queueInputBuffer(i, 0, len, pts[in] * 1000L, 0);
                            sendOffset += len;
                            if (sendOffset >= lengths[in]) {
                                ++in;
                                sendOffset = 0;
                            } else
                                fragments++;
                        }
                    }
                }
                int j = codec.dequeueOutputBuffer(info, 2000);
                if (j == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED)
                    System.out.println("OUTPUT " + codec.getOutputFormat());
                if (j < 0)
                    continue;
                eosOut = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                boolean render = info.size > 0 && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0;
                codec.releaseOutputBuffer(j, render);
                if (!render)
                    continue;
                require(out < n && ordered[out] * 1000L == info.presentationTimeUs,
                        "PTS at " + out + " actual=" + info.presentationTimeUs);
                require(available.tryAcquire(1200, TimeUnit.MILLISECONDS), "texture timeout");
                grab();
                require(available.availablePermits() == 0, "unexpected extra frame");
                if (out == 0)
                    System.out.println(
                            "TEX dataspace=" + texture.getDataSpace() + " m=" + Arrays.toString(matrix));
                int run = Metrics.longestStripe(refs[out], luma());
                if (run >= 50)
                    stripes++;
                longest = Math.max(longest, run);
                ++out;
            }
            System.out.println("RESULT target=direct in=" + in + " count=" + out + " fragments=" + fragments
                    + " elapsed_ms=" + (System.nanoTime() - start) / 1000000 + " eos=" + eosOut);
            require(in == n && out == n && eosOut, "incomplete output");
            codec.release();
            codec = null;
            System.out.println("CHECK mode=" + mode + " pieces=" + pieces + " input=" + capacity
                    + " stripes=" + stripes + " total=" + n + " longest=" + longest);
            if (!mode.equals("measure")) {
                boolean old = mode.equals("original");
                require(old ? capacity == MIB : capacity >= 8 * MIB, "unexpected input size");
                require(fragments == (old || forceSplit ? pieces - 1 : 0), "unexpected fragment count");
                int expected = (old || forceSplit) && pieces > 1 ? n : 0;
                require(stripes == expected, "expected " + expected + " frames with a stripe");
                System.out.println("PASS " + mode);
            }
        } finally {
            if (codec != null)
                codec.release();
            if (surface != null)
                surface.release();
            if (texture != null)
                texture.release();
            callbacks.quitSafely();
            callbacks.join(1000);
            if (!EGL_NO_DISPLAY.equals(display)) {
                eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
                if (!EGL_NO_SURFACE.equals(pbuffer))
                    eglDestroySurface(display, pbuffer);
                if (!EGL_NO_CONTEXT.equals(context))
                    eglDestroyContext(display, context);
                eglTerminate(display);
            }
        }
    }

    private byte[] luma() {
        byte[] y = new byte[columns * height];
        int dst = 0;
        for (int row = height - 1; row >= 0; row--) {
            int p = 4 * columns * row;
            for (int x = 0; x < columns; x++, p += 4) {
                int r = rgba[p] & 255, g = rgba[p + 1] & 255, b = rgba[p + 2] & 255;
                y[dst++] = (byte) ((54 * r + 183 * g + 19 * b + 128) >> 8);
            }
        }
        return y;
    }

    public static void main(String[] args) {
        try {
            require(args.length == 2 && args[1].matches("measure|original|explicit|fragmented|patched"),
                    "Usage: StripeCheck pattern.bin measure|original|explicit|fragmented|patched");
            if (Looper.getMainLooper() == null)
                Looper.prepareMainLooper();
            byte[][] refs = new byte[FRAMES][96 * 816];
            int pieces;
            byte[] video;
            try (DataInputStream in =
                            new DataInputStream(new BufferedInputStream(new FileInputStream(args[0])))) {
                require(in.readLong() == 0x4845564343484b31L, "Expect HEVCCHK1");
                pieces = in.readInt();
                int length = in.readInt();
                require(pieces >= 1 && pieces <= 3 && length > 1024 && length <= 13 * MIB, "bad length");
                video = new byte[length];
                in.readFully(video);
                for (byte[] frame : refs) in.readFully(frame);
                require(in.read() == -1, "trailing data");
            }
            new StripeCheck().run(ByteBuffer.wrap(video), refs, pieces, args[1]);
            System.exit(0);
        } catch (Throwable t) {
            t.printStackTrace(System.out);
            System.exit(2);
        }
    }
}

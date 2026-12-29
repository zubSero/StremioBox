// SPDX-License-Identifier: MIT
// Offscreen Android 16 MediaCodec -> SurfaceTexture -> GLES diagnostic.
import android.graphics.SurfaceTexture;
import android.media.MediaCodec;
import android.media.MediaExtractor;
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

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.Arrays;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

import static android.opengl.EGL14.*;
import static android.opengl.GLES20.*;

/** Pass a local 48-frame test clip generated with the accompanying recipe. */
public final class VideoProbe {
    private static final int FRAMES = 48;
    private static final int OES = GLES11Ext.GL_TEXTURE_EXTERNAL_OES;

    // Test the final rendered pixels, not the contents of CPU-mapped codec buffers.
    // Input stripes advance 13 rows per frame. Skip two pixels around each
    // transition for chroma sampling, cropping inset and compression tolerances.
    static final class Sample {
        int checked, bad, tailBad, worstRow = -1, worstCount;

        Sample(byte[] rgba, int width, int height, int n) {
            for (int y = 0; y < height; ++y) {
                int phase = (y + 13 * n) % 128;
                if (phase % 64 < 2 || phase % 64 >= 62) continue;
                int rowBad = 0;
                // OpenGL returns bottom row first. The vertex shader already
                // applies SurfaceTexture's matrix, including its vertical flip.
                int i = 4 * (height - 1 - y) * width;
                for (int x = 0; x < width; ++x, i += 4) {
                    int r = rgba[i] & 255, g = rgba[i+1] & 255, b = rgba[i+2] & 255;
                    if ((phase < 64 ? g > 90 : g < 155)
                            || Math.abs(r - g) > 24 || Math.abs(b - g) > 24) {
                        ++rowBad;
                    }
                }
                checked += width;
                bad += rowBad;
                if (y >= height - 64) tailBad += rowBad;
                if (rowBad > worstCount) {
                    worstCount = rowBad;
                    worstRow = y;
                }
            }
        }
    }

    private static void selfTest() {
        int w = 12, h = 1396;
        byte[] image = new byte[4 * w * h];
        for (int n = 0; n < FRAMES; ++n) {
            for (int y = 0; y < h; ++y) {
                int row = h - y - 1;
                boolean high = ((y + n * 13) / 64) % 2 == 1;
                Arrays.fill(image, row * w * 4, (row + 1) * w * 4, (byte)(high ? 214 : 51));
            }
            Sample clean = new Sample(image, w, h, n);
            require(clean.bad == 0 && clean.checked > w * h * 9 / 10, "clean stripes");
            require(new Sample(image, w, h, n + 1).bad > w * h / 8, "wrong timestamp");
            Arrays.fill(image, 0, 4 * w * 16, (byte)127);
            Sample damaged = new Sample(image, w, h, n);
            require(damaged.bad >= 12 * w && damaged.tailBad == damaged.bad
                    && damaged.worstRow >= h - 16, "damaged bottom rows");
        }
        System.out.println("PASS: clean, shifted and damaged stripe detection");
    }

    private static void require(boolean value, String message) {
        if (!value) throw new IllegalStateException(message);
    }

    private static void checkGL(String stage) {
        int error = glGetError();
        if (error != GL_NO_ERROR) throw new IllegalStateException(stage + " GL error " + error);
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
    private final HandlerThread callbacks = new HandlerThread("VideoProbe-frames");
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
        // Keep full vertical resolution. Sample one column per eight pixels.
        columns = width / 8;
        height = videoHeight;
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
        context = eglCreateContext(display, configs[0], EGL_NO_CONTEXT,
                new int[]{EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE}, 0);
        require(!EGL_NO_CONTEXT.equals(context), "eglCreateContext");
        pbuffer = eglCreatePbufferSurface(display, configs[0],
                new int[]{EGL_WIDTH, columns, EGL_HEIGHT, height, EGL_NONE}, 0);
        require(!EGL_NO_SURFACE.equals(pbuffer), "eglCreatePbufferSurface");
        require(eglMakeCurrent(display, pbuffer, pbuffer, context), "eglMakeCurrent");
        System.out.println("GPU " + glGetString(GL_RENDERER) + " sampling=" + columns + "x" + height);
        int vs = shader(GL_VERTEX_SHADER,
                "attribute vec2 a; uniform mat4 m; varying highp vec2 uv;" +
                "void main(){gl_Position=vec4(a,0.,1.);uv=(m*vec4(a*.5+.5,0.,1.)).xy;}");
        int fs = shader(GL_FRAGMENT_SHADER,
                "#extension GL_OES_EGL_image_external : require\n" +
                "precision highp float; varying highp vec2 uv; uniform samplerExternalOES tex;" +
                "void main(){gl_FragColor=texture2D(tex,uv);}");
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
        vertices.put(new float[]{-1,-1, 1,-1, -1,1, 1,1}).rewind();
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
        texture.setDefaultBufferSize(width, height);
        texture.setOnFrameAvailableListener(t -> available.release(), new Handler(callbacks.getLooper()));
        surface = new Surface(texture);
    }

    private Sample readFrame(int index) throws InterruptedException {
        require(available.tryAcquire(4, TimeUnit.SECONDS), "SurfaceTexture callback timeout");
        texture.updateTexImage();
        texture.getTransformMatrix(matrix);
        if (index == 0) {
            System.out.println("MATRIX " + Arrays.toString(matrix)
                    + " dataspace=0x" + Integer.toHexString(texture.getDataSpace()));
        }
        glUniformMatrix4fv(matrixLocation, 1, false, matrix, 0);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        pixels.clear();
        glReadPixels(0, 0, columns, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
        checkGL("readback");
        pixels.rewind();
        pixels.get(rgba);
        return new Sample(rgba, columns, height, index);
    }

    private boolean decode(MediaExtractor extractor, MediaCodec codec) throws Exception {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        boolean inputEnded = false, outputEnded = false;
        int inputs = 0, frames = 0, damaged = 0;
        long bad = 0, checked = 0, tailBad = 0;
        while (!outputEnded) {
            if (!inputEnded) {
                int i = codec.dequeueInputBuffer(2000);
                if (i >= 0) {
                    ByteBuffer input = codec.getInputBuffer(i);
                    input.clear();
                    int size = extractor.readSampleData(input, 0);
                    if (size < 0) {
                        codec.queueInputBuffer(i, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                        inputEnded = true;
                    } else {
                        require(++inputs <= FRAMES, "Expected only 48 input frames");
                        codec.queueInputBuffer(i, 0, size, extractor.getSampleTime(), 0);
                        extractor.advance();
                    }
                }
            }
            int o = codec.dequeueOutputBuffer(info, 2000);
            if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                System.out.println("OUTPUT " + codec.getOutputFormat());
            } else if (o >= 0) {
                outputEnded = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                boolean render = info.size > 0 && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0;
                codec.releaseOutputBuffer(o, render);
                if (!render) continue;
                // Drain each frame before releasing the next so acquireLatest
                // cannot silently skip a corrupt frame.
                long n = Math.round(info.presentationTimeUs * 24.0 / 1000000.0);
                require(n == frames, "Expected frame " + frames + ", got PTS " + info.presentationTimeUs);
                Sample sample = readFrame(frames);
                if (sample.bad > 0) {
                    ++damaged;
                    System.out.println("MISMATCH frame=" + frames + " bad=" + sample.bad
                            + " tail64=" + sample.tailBad + " worstY=" + sample.worstRow
                            + " columns=" + sample.worstCount);
                }
                checked += sample.checked;
                bad += sample.bad;
                tailBad += sample.tailBad;
                ++frames;
            }
        }
        System.out.println("RESULT inputs=" + inputs + " frames=" + frames + " checked=" + checked
                + " damagedFrames=" + damaged + " bad=" + bad + " tail64=" + tailBad + " eos=true");
        return inputs == FRAMES && frames == FRAMES && bad == 0;
    }

    private boolean run(String file) throws Exception {
        MediaExtractor extractor = new MediaExtractor();
        MediaCodec codec = null;
        try {
            extractor.setDataSource(file);
            MediaFormat format = extractor.getTrackFormat(0);
            require("video/hevc".equals(format.getString(MediaFormat.KEY_MIME)), "Expected HEVC track 0");
            extractor.selectTrack(0);
            System.out.println("INPUT " + format);
            setup(format.getInteger(MediaFormat.KEY_WIDTH), format.getInteger(MediaFormat.KEY_HEIGHT));
            codec = MediaCodec.createByCodecName("c2.ffmpeg.hevc.decoder");
            codec.configure(format, surface, null, 0);
            codec.start();
            return decode(extractor, codec);
        } finally {
            if (codec != null) codec.release();
            extractor.release();
            if (surface != null) surface.release();
            if (texture != null) texture.release();
            callbacks.quitSafely();
            callbacks.join(1000);
            if (!EGL_NO_DISPLAY.equals(display)) {
                eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
                if (!EGL_NO_SURFACE.equals(pbuffer)) eglDestroySurface(display, pbuffer);
                if (!EGL_NO_CONTEXT.equals(context)) eglDestroyContext(display, context);
                eglTerminate(display);
            }
        }
    }

    public static void main(String[] args) {
        if (args.length == 1 && "--self-test".equals(args[0])) {
            selfTest();
            return;
        }
        Thread timeout = new Thread(() -> {
            try {
                Thread.sleep(90000);
                System.err.println("TIMEOUT waiting for codec or GPU");
                Runtime.getRuntime().halt(124);
            } catch (InterruptedException ignored) {}
        }, "VideoProbe-deadline");
        timeout.setDaemon(true);
        timeout.start();
        int status = 2;
        try {
            require(args.length == 1, "Usage: VideoProbe /data/local/tmp/stripes.mp4");
            if (Looper.getMainLooper() == null) Looper.prepareMainLooper();
            status = new VideoProbe().run(args[0]) ? 0 : 1;
        } catch (Throwable t) {
            t.printStackTrace();
        }
        System.exit(status);
    }
}

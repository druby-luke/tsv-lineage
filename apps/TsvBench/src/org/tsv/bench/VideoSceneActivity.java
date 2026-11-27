package org.tsv.bench;

import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Shader;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.widget.FrameLayout;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Scene 6: H.264 playback to a SurfaceView. Nothing is bundled or downloaded: on start a
 * 4 s 1280x720@30 clip is generated in memory with an AVC encoder (software c2.android
 * encoder preferred), then decoded in a loop (default decoder for video/avc) and released to
 * the SurfaceView with presentation timestamps. Reports decoded, rendered and dropped frames
 * and the spacing of actually rendered frames (OnFrameRenderedListener).
 */
public class VideoSceneActivity extends SceneActivity implements SurfaceHolder.Callback {
    private static final String MIME = "video/avc";
    private static final int W = 1280, H = 720, FPS = 30, FRAMES = 120;
    private static final long FRAME_US = 1_000_000L / FPS;

    private final HandlerThread codecThread = new HandlerThread("TsvBench-codec");
    private Handler ch;
    private Surface surface;
    private MediaFormat encFormat;
    private final List<byte[]> samples = new ArrayList<>();
    private volatile boolean prepared;
    private String encoderName = "?", decoderName = "?";
    private long prepMs;

    // Codec thread only.
    private MediaCodec dec;
    private long baseNs;
    private long inputCount;
    private final ArrayDeque<long[]> pending = new ArrayDeque<>();
    private boolean counting;
    private int decoded, queuedRender, droppedLate, rendered;
    private long lastRenderNs;
    private final Stats.FloatList renderIv = new Stats.FloatList();
    private boolean released;

    @Override
    protected boolean readyOnCreate() { return false; }

    @Override
    protected View createContent() {
        codecThread.start();
        ch = new Handler(codecThread.getLooper());
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);
        SurfaceView sv = new SurfaceView(this);
        sv.getHolder().addCallback(this);
        int w = getResources().getDisplayMetrics().widthPixels;
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(w, w * H / W);
        lp.gravity = Gravity.CENTER;
        root.addView(sv, lp);
        new Thread(this::prepare, "TsvBench-enc").start();
        return root;
    }

    // ---- clip generation -------------------------------------------------------------

    private void prepare() {
        long t0 = SystemClock.elapsedRealtime();
        MediaCodec enc = null;
        Surface in = null;
        try {
            MediaFormat f = MediaFormat.createVideoFormat(MIME, W, H);
            f.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            f.setInteger(MediaFormat.KEY_BIT_RATE, 4_000_000);
            f.setInteger(MediaFormat.KEY_FRAME_RATE, FPS);
            f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);
            try {
                enc = MediaCodec.createByCodecName("c2.android.avc.encoder");
            } catch (Exception e) {
                enc = MediaCodec.createEncoderByType(MIME);
            }
            encoderName = enc.getName();
            enc.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            in = enc.createInputSurface();
            enc.start();
            final MediaCodec fenc = enc;
            final Exception[] drainErr = {null};
            Thread drain = new Thread(() -> {
                MediaCodec.BufferInfo bi = new MediaCodec.BufferInfo();
                try {
                    while (true) {
                        int idx = fenc.dequeueOutputBuffer(bi, 10_000);
                        if (idx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                            encFormat = fenc.getOutputFormat();
                        } else if (idx >= 0) {
                            ByteBuffer b = fenc.getOutputBuffer(idx);
                            if ((bi.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0
                                    && bi.size > 0 && b != null) {
                                byte[] d = new byte[bi.size];
                                b.position(bi.offset);
                                b.get(d);
                                synchronized (samples) { samples.add(d); }
                            }
                            fenc.releaseOutputBuffer(idx, false);
                            if ((bi.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) break;
                        }
                        if (Thread.interrupted()) break;
                    }
                } catch (Exception e) {
                    drainErr[0] = e;
                }
            }, "TsvBench-drain");
            drain.start();

            Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            Paint bg = new Paint();
            for (int i = 0; i < FRAMES; i++) {
                Canvas c;
                try {
                    c = in.lockHardwareCanvas();
                } catch (RuntimeException e) {
                    c = in.lockCanvas(null);
                }
                float t = i / (float) FPS;
                bg.setShader(new LinearGradient(0, 0, W, H, 0xFF203040 + (i % 60) * 2,
                        0xFF402030, Shader.TileMode.MIRROR));
                c.drawRect(0, 0, W, H, bg);
                for (int k = 0; k < 24; k++) {
                    p.setColor(PALETTE[k % PALETTE.length]);
                    float x = (float) (W / 2 + (W / 2.4) * Math.sin(t * (0.7 + k * 0.13) + k));
                    float y = (float) (H / 2 + (H / 2.4) * Math.cos(t * (0.9 + k * 0.11) + k * 2));
                    c.drawCircle(x, y, 30 + (k % 5) * 10, p);
                }
                p.setColor(0xFFFFFFFF);
                p.setTextSize(64);
                c.drawText("TsvBench frame " + i, 40, 90, p);
                in.unlockCanvasAndPost(c);
            }
            enc.signalEndOfInputStream();
            drain.join(20_000);
            if (drain.isAlive()) {
                drain.interrupt();
                throw new IllegalStateException("encoder drain timeout");
            }
            if (drainErr[0] != null) throw drainErr[0];
            if (encFormat == null) throw new IllegalStateException("no encoder output format");
            synchronized (samples) {
                if (samples.size() < FPS) {
                    throw new IllegalStateException("only " + samples.size() + " samples");
                }
            }
            prepMs = SystemClock.elapsedRealtime() - t0;
            prepared = true;
            main.post(this::maybeStart);
        } catch (Exception e) {
            Log.w(Bench.TAG, "video prepare failed", e);
            final String msg = "prepare: " + e;
            main.post(() -> fail(msg));
        } finally {
            if (enc != null) {
                try { enc.stop(); } catch (Exception ignored) { }
                enc.release();
            }
            if (in != null) in.release();
        }
    }

    // ---- playback --------------------------------------------------------------------

    @Override public void surfaceCreated(SurfaceHolder h) {
        surface = h.getSurface();
        maybeStart();
    }

    @Override public void surfaceChanged(SurfaceHolder h, int f, int w, int hh) {}

    @Override public void surfaceDestroyed(SurfaceHolder h) {
        stopDecoder();
        surface = null;
    }

    private void maybeStart() {
        if (!prepared || surface == null || isFinishing()) return;
        final Surface s = surface;
        ch.post(() -> {
            if (dec != null || released) return;
            try {
                startDecoder(s);
                main.post(this::sceneReady);
            } catch (Exception e) {
                Log.w(Bench.TAG, "decoder start failed", e);
                final String msg = "decoder: " + e;
                main.post(() -> fail(msg));
            }
        });
    }

    private void startDecoder(Surface s) throws Exception {
        MediaFormat df = MediaFormat.createVideoFormat(MIME, W, H);
        if (encFormat.containsKey("csd-0")) df.setByteBuffer("csd-0", encFormat.getByteBuffer("csd-0"));
        if (encFormat.containsKey("csd-1")) df.setByteBuffer("csd-1", encFormat.getByteBuffer("csd-1"));
        dec = MediaCodec.createDecoderByType(MIME);
        decoderName = dec.getName();
        final int n;
        synchronized (samples) { n = samples.size(); }
        dec.setCallback(new MediaCodec.Callback() {
            @Override
            public void onInputBufferAvailable(MediaCodec c, int idx) {
                if (released) return;
                int k = (int) (inputCount % n);
                byte[] d;
                synchronized (samples) { d = samples.get(k); }
                ByteBuffer b = c.getInputBuffer(idx);
                b.clear();
                b.put(d);
                c.queueInputBuffer(idx, 0, d.length, inputCount * FRAME_US,
                        k == 0 ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0);
                inputCount++;
            }

            @Override
            public void onOutputBufferAvailable(MediaCodec c, int idx, MediaCodec.BufferInfo info) {
                if (released) return;
                if (counting) decoded++;
                pending.add(new long[] {idx, info.presentationTimeUs});
                pump();
            }

            @Override
            public void onError(MediaCodec c, MediaCodec.CodecException e) {
                Log.w(Bench.TAG, "decoder error", e);
                final String msg = "decoder error: " + e.getDiagnosticInfo();
                main.post(() -> fail(msg));
            }

            @Override
            public void onOutputFormatChanged(MediaCodec c, MediaFormat f) {}
        }, ch);
        dec.setOnFrameRenderedListener((c, ptsUs, nanoTime) -> {
            if (!counting) return;
            rendered++;
            if (lastRenderNs != 0) renderIv.add((nanoTime - lastRenderNs) / 1e6f);
            lastRenderNs = nanoTime;
        }, ch);
        dec.configure(df, s, null, 0);
        baseNs = System.nanoTime() + 150_000_000L;
        dec.start();
        ch.post(pumpLoop);
    }

    private final Runnable pumpLoop = new Runnable() {
        @Override public void run() {
            if (released || dec == null) return;
            pump();
            ch.postDelayed(this, 4);
        }
    };

    /** Releases decoded frames ~2 vsyncs before they are due; drops ones already late. */
    private void pump() {
        long now = System.nanoTime();
        long periodNs = (long) (periodMs * 1e6);
        while (!pending.isEmpty()) {
            long[] head = pending.peek();
            long due = baseNs + head[1] * 1000L;
            if (due - now > 2 * periodNs) break;
            pending.poll();
            int idx = (int) head[0];
            try {
                if (now - due > periodNs) {
                    dec.releaseOutputBuffer(idx, false);
                    if (counting) droppedLate++;
                } else {
                    dec.releaseOutputBuffer(idx, due);
                    if (counting) queuedRender++;
                }
            } catch (IllegalStateException e) {
                return;
            }
        }
    }

    private void stopDecoder() {
        final CountDownLatch done = new CountDownLatch(1);
        ch.post(() -> {
            released = true;
            if (dec != null) {
                try { dec.stop(); } catch (Exception ignored) { }
                dec.release();
                dec = null;
            }
            pending.clear();
            done.countDown();
        });
        try { done.await(2, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
    }

    @Override
    protected void onMeasureStart() {
        ch.post(() -> {
            decoded = queuedRender = droppedLate = rendered = 0;
            lastRenderNs = 0;
            renderIv.clear();
            counting = true;
        });
    }

    @Override
    protected void onMeasureStop() {
        ch.post(() -> counting = false);
    }

    @Override
    protected void collectExtras(ExtrasCallback cb) {
        // Give in-flight frames ~100 ms to report rendering before summarizing.
        ch.postDelayed(() -> {
            JSONObject e = new JSONObject();
            try {
                float secs = durationMs / 1000f;
                e.put("encoder", encoderName);
                e.put("decoder", decoderName);
                e.put("clip", W + "x" + H + "@" + FPS);
                synchronized (samples) { e.put("clip_frames", samples.size()); }
                e.put("prep_ms", prepMs);
                Stats.put(e, "expected_frames", secs * FPS);
                e.put("decoded", decoded);
                e.put("queued_for_render", queuedRender);
                e.put("rendered", rendered);
                e.put("dropped_late", droppedLate);
                e.put("dropped_compositor", Math.max(0, queuedRender - rendered));
                Stats.put(e, "render_fps", rendered / secs);
                float[] iv = renderIv.sorted();
                e.put("render_interval_ms", Stats.summary(iv));
                int longIv = 0;
                for (float v : iv) if (v >= 1.5f * 1000f / FPS) longIv++;
                e.put("render_long_intervals", longIv);
            } catch (JSONException ignored) {
            }
            cb.done(e);
        }, 100);
    }

    @Override
    protected void onDestroy() {
        stopDecoder();
        codecThread.quitSafely();
        super.onDestroy();
    }
}

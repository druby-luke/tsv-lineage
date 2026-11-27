package org.tsv.bench;

import android.os.Handler;
import android.os.HandlerThread;
import android.view.Choreographer;
import android.view.FrameMetrics;
import android.view.Window;

import org.json.JSONException;
import org.json.JSONObject;

/**
 * Collects per-frame data for one window while {@link #start()}ed:
 *  - FrameMetrics (HWUI render pipeline of this window: total, GPU, draw, sync, ...)
 *  - Choreographer vsync timestamps on the main thread (missed vsyncs = gaps >= 1.5 periods)
 */
final class FrameCollector implements Window.OnFrameMetricsAvailableListener, Choreographer.FrameCallback {
    private final HandlerThread thread = new HandlerThread("TsvBench-fm");
    private Handler handler;
    private Window window;
    private volatile boolean measuring;
    private boolean ticking;
    private long startNs, stopNs;

    // Guarded by this.
    private final Stats.FloatList total = new Stats.FloatList();
    private final Stats.FloatList gpu = new Stats.FloatList();
    private final Stats.FloatList draw = new Stats.FloatList();
    private final Stats.FloatList sync = new Stats.FloatList();
    private final Stats.FloatList ui = new Stats.FloatList(); // input + animation + layout/measure
    private final Stats.FloatList swap = new Stats.FloatList(); // command issue + swap buffers
    private final Stats.FloatList fmGaps = new Stats.FloatList(); // VSYNC_TIMESTAMP gaps between drawn frames
    private long lastFmVsync;
    private int overDeadline;
    private int deadlineKnown;
    private int droppedReports;

    // Main thread only.
    private final Stats.LongList vsyncs = new Stats.LongList();

    void attach(Window w) {
        window = w;
        thread.start();
        handler = new Handler(thread.getLooper());
        w.addOnFrameMetricsAvailableListener(this, handler);
        ticking = true;
        Choreographer.getInstance().postFrameCallback(this);
    }

    void detach() {
        ticking = false;
        Choreographer.getInstance().removeFrameCallback(this);
        if (window != null) {
            try {
                window.removeOnFrameMetricsAvailableListener(this);
            } catch (RuntimeException ignored) {
            }
            window = null;
        }
        thread.quitSafely();
    }

    void start() {
        synchronized (this) {
            total.clear(); gpu.clear(); draw.clear(); sync.clear(); ui.clear(); swap.clear(); fmGaps.clear();
            overDeadline = 0; deadlineKnown = 0; droppedReports = 0; lastFmVsync = 0;
        }
        vsyncs.clear();
        startNs = System.nanoTime();
        measuring = true;
    }

    void stop() {
        measuring = false;
        stopNs = System.nanoTime();
    }

    boolean isMeasuring() { return measuring; }

    @Override
    public void doFrame(long frameTimeNanos) {
        if (measuring) vsyncs.add(frameTimeNanos);
        if (ticking) Choreographer.getInstance().postFrameCallback(this);
    }

    private static float ms(long ns) { return ns / 1e6f; }

    @Override
    public void onFrameMetricsAvailable(Window w, FrameMetrics fm, int dropCountSinceLastInvocation) {
        if (!measuring) return;
        if (fm.getMetric(FrameMetrics.FIRST_DRAW_FRAME) == 1) return;
        long totalNs = fm.getMetric(FrameMetrics.TOTAL_DURATION);
        long deadline = fm.getMetric(FrameMetrics.DEADLINE);
        long vsync = fm.getMetric(FrameMetrics.VSYNC_TIMESTAMP);
        synchronized (this) {
            total.add(ms(totalNs));
            gpu.add(ms(fm.getMetric(FrameMetrics.GPU_DURATION)));
            draw.add(ms(fm.getMetric(FrameMetrics.DRAW_DURATION)));
            sync.add(ms(fm.getMetric(FrameMetrics.SYNC_DURATION)));
            ui.add(ms(fm.getMetric(FrameMetrics.INPUT_HANDLING_DURATION)
                    + fm.getMetric(FrameMetrics.ANIMATION_DURATION)
                    + fm.getMetric(FrameMetrics.LAYOUT_MEASURE_DURATION)));
            swap.add(ms(fm.getMetric(FrameMetrics.COMMAND_ISSUE_DURATION)
                    + fm.getMetric(FrameMetrics.SWAP_BUFFERS_DURATION)));
            if (deadline > 0) {
                deadlineKnown++;
                if (totalNs > deadline) overDeadline++;
            }
            if (lastFmVsync != 0 && vsync > lastFmVsync) fmGaps.add(ms(vsync - lastFmVsync));
            lastFmVsync = vsync;
            droppedReports += dropCountSinceLastInvocation;
        }
    }

    /** Builds the per-scene result. periodMs = display refresh period. */
    JSONObject result(float periodMs) throws JSONException {
        JSONObject o = new JSONObject();
        float seconds = (stopNs - startNs) / 1e9f;
        float[] t, g, d, s, u, sw, gaps;
        int od, dk, dr;
        synchronized (this) {
            t = total.sorted(); g = gpu.sorted(); d = draw.sorted(); s = sync.sorted();
            u = ui.sorted(); sw = swap.sorted(); gaps = fmGaps.raw();
            od = overDeadline; dk = deadlineKnown; dr = droppedReports;
        }
        Stats.put(o, "seconds", seconds);
        o.put("frames", t.length);
        Stats.put(o, "fps", seconds > 0 ? t.length / seconds : Float.NaN);
        o.put("total_ms", Stats.summary(t));
        Stats.put(o, "jank_pct", Stats.pctOver(t, 16.7f));
        Stats.put(o, "over33_pct", Stats.pctOver(t, 33.4f));
        Stats.put(o, "over_deadline_pct", dk > 0 ? 100f * od / dk : Float.NaN);
        o.put("gpu_ms", Stats.summary(g));
        o.put("draw_ms", Stats.summary(d));
        o.put("sync_ms", Stats.summary(s));
        o.put("ui_thread_ms", Stats.summary(u));
        o.put("issue_swap_ms", Stats.summary(sw));
        o.put("fm_dropped_reports", dr);

        // Gaps between consecutive drawn frames' vsyncs (frames this window did not produce).
        int fmLong = 0, fmMissed = 0;
        for (float gap : gaps) {
            if (gap >= 1.5f * periodMs) {
                fmLong++;
                fmMissed += Math.max(1, Math.round(gap / periodMs) - 1);
            }
        }
        o.put("frame_gaps_long", fmLong);
        o.put("frame_gaps_missed_vsyncs", fmMissed);

        // Choreographer: main-thread vsync-to-vsync intervals.
        int n = vsyncs.size();
        float[] iv = new float[Math.max(0, n - 1)];
        int longIv = 0, missed = 0;
        for (int i = 1; i < n; i++) {
            float gap = ms(vsyncs.get(i) - vsyncs.get(i - 1));
            iv[i - 1] = gap;
            if (gap >= 1.5f * periodMs) {
                longIv++;
                missed += Math.max(1, Math.round(gap / periodMs) - 1);
            }
        }
        float expected = seconds * 1000f / periodMs;
        JSONObject v = new JSONObject();
        Stats.put(v, "period_ms", periodMs);
        v.put("callbacks", n);
        Stats.put(v, "expected", expected);
        Stats.put(v, "fps", seconds > 0 ? n / seconds : Float.NaN);
        v.put("long_intervals", longIv);
        v.put("missed_vsyncs", missed);
        java.util.Arrays.sort(iv);
        v.put("interval_ms", Stats.summary(iv));
        o.put("choreographer", v);
        o.put("missed_vsyncs", missed);
        return o;
    }
}

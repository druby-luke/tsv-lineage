package org.tsv.bench;

import android.animation.ValueAnimator;
import android.app.Activity;
import android.content.pm.ActivityInfo;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Choreographer;
import android.view.Display;
import android.view.View;
import android.view.WindowManager;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONException;
import org.json.JSONObject;

/**
 * Base for all scenes. Timeline: content created -> sceneReady() -> warm-up (not counted)
 * -> measure for duration -> collect extras -> store result in {@link Bench} -> finish().
 * Motion is a function of time since the first frame, so every run shows the same motion.
 */
abstract class SceneActivity extends Activity implements Choreographer.FrameCallback {
    interface ExtrasCallback {
        void done(JSONObject extras);
    }

    protected final Handler main = new Handler(Looper.getMainLooper());
    protected String sceneId;
    protected int warmupMs;
    protected int durationMs;
    protected float periodMs = 1000f / 60f;
    protected float refreshHz = 60f;

    private final FrameCollector collector = new FrameCollector();
    private long firstFrameNs;
    private boolean ticking;
    private boolean ready;
    private boolean delivered;
    private boolean interrupted;
    private String error;

    private final Runnable watchdog = () -> {
        if (!delivered) {
            error = "watchdog timeout";
            Log.w(Bench.TAG, "scene=" + sceneId + " watchdog fired");
            if (collector.isMeasuring()) collector.stop();
            deliver(new JSONObject());
        }
    };

    /** Builds the scene's content view. */
    protected abstract View createContent();

    /** Return false if the scene calls {@link #sceneReady()} itself (e.g. after a page load). */
    protected boolean readyOnCreate() { return true; }

    /** Called once per vsync with seconds since the first frame. */
    protected void onTick(float t) {}

    protected void onMeasureStart() {}

    protected void onMeasureStop() {}

    /** Scene-specific numbers, added to the result under "extra". */
    protected void collectExtras(ExtrasCallback cb) { cb.done(null); }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        sceneId = getIntent().getStringExtra(Bench.EXTRA_SCENE);
        warmupMs = getIntent().getIntExtra(Bench.EXTRA_WARMUP_MS, 2000);
        durationMs = getIntent().getIntExtra(Bench.EXTRA_DURATION_MS, 15000);
        applyOrientation(this, getIntent().getStringExtra(Bench.EXTRA_ORIENTATION));
        Display d = getDisplay();
        if (d != null && d.getRefreshRate() > 1f) {
            refreshHz = d.getRefreshRate();
            periodMs = 1000f / refreshHz;
        }
        setContentView(createContent());
        collector.attach(getWindow());
        ticking = true;
        Choreographer.getInstance().postFrameCallback(this);
        main.postDelayed(watchdog, warmupMs + durationMs + 30000L);
        if (readyOnCreate()) main.post(this::sceneReady);
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT, () -> fail("cancelled"));
    }

    static void applyOrientation(Activity a, String o) {
        if (o == null || o.isEmpty() || "portrait".equals(o)) {
            a.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
        } else if ("landscape".equals(o)) {
            a.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);
        } else {
            a.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        }
    }

    @Override
    public void doFrame(long frameTimeNanos) {
        if (!ticking) return;
        if (firstFrameNs == 0) firstFrameNs = frameTimeNanos;
        onTick((frameTimeNanos - firstFrameNs) / 1e9f);
        Choreographer.getInstance().postFrameCallback(this);
    }

    /** Seconds since the first frame, for code outside onTick. */
    protected float sceneSeconds() {
        return firstFrameNs == 0 ? 0f : (System.nanoTime() - firstFrameNs) / 1e9f;
    }

    protected final void sceneReady() {
        if (ready || delivered) return;
        ready = true;
        main.postDelayed(this::beginMeasure, warmupMs);
    }

    protected final void fail(String why) {
        if (delivered) return;
        error = why;
        Log.w(Bench.TAG, "scene=" + sceneId + " error=" + why);
        if (collector.isMeasuring()) collector.stop();
        deliver(new JSONObject());
    }

    private void beginMeasure() {
        if (delivered) return;
        collector.start();
        onMeasureStart();
        main.postDelayed(this::endMeasure, durationMs);
    }

    private void endMeasure() {
        if (delivered) return;
        collector.stop();
        onMeasureStop();
        final boolean[] once = {false};
        Runnable timeout = () -> {
            if (!once[0]) {
                once[0] = true;
                JSONObject e = new JSONObject();
                try { e.put("error", "extras timeout"); } catch (JSONException ignored) { }
                deliver(e);
            }
        };
        main.postDelayed(timeout, 5000);
        collectExtras(extras -> main.post(() -> {
            if (once[0]) return;
            once[0] = true;
            main.removeCallbacks(timeout);
            deliver(extras);
        }));
    }

    private void deliver(JSONObject extras) {
        if (delivered) return;
        delivered = true;
        main.removeCallbacks(watchdog);
        JSONObject r;
        try {
            r = collector.result(periodMs);
            r.put("scene", sceneId);
            Bench.Scene s = Bench.find(sceneId);
            r.put("title", s != null ? s.title : sceneId);
            r.put("warmup_ms", warmupMs);
            r.put("duration_ms", durationMs);
            Stats.put(r, "refresh_hz", refreshHz);
            DisplayMetrics dm = getResources().getDisplayMetrics();
            View root = getWindow().getDecorView();
            r.put("window", root.getWidth() + "x" + root.getHeight());
            r.put("density_dpi", dm.densityDpi);
            Stats.put(r, "animator_duration_scale", ValueAnimator.getDurationScale());
            if (interrupted) r.put("interrupted", true);
            if (error != null) r.put("error", error);
            if (extras != null) r.put("extra", extras);
        } catch (JSONException e) {
            r = new JSONObject();
        }
        Bench.put(sceneId, r);
        ticking = false;
        Choreographer.getInstance().removeFrameCallback(this);
        collector.detach();
        setResult(RESULT_OK);
        finish();
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!delivered && collector.isMeasuring()) interrupted = true;
    }

    @Override
    protected void onDestroy() {
        main.removeCallbacksAndMessages(null);
        if (!delivered) {
            ticking = false;
            Choreographer.getInstance().removeFrameCallback(this);
            collector.detach();
        }
        super.onDestroy();
    }


    protected int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    /** Triangle wave in [0, 1] with the given period, starting at 0. */
    static float tri(float t, float period) {
        float x = (t / period) % 1f;
        return x < 0.5f ? x * 2f : 2f - x * 2f;
    }

    static final int[] PALETTE = {
        0xFF4E79A7, 0xFFF28E2B, 0xFFE15759, 0xFF76B7B2, 0xFF59A14F,
        0xFFEDC948, 0xFFB07AA1, 0xFFFF9DA7, 0xFF9C755F, 0xFFBAB0AC,
    };
}

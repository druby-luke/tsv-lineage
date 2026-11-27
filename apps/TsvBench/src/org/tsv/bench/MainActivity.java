package org.tsv.bench;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Display;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * Launcher: "Run all" plus one button per scene. Also drives unattended runs:
 *   am start -n org.tsv.bench/.MainActivity --ez autorun true --es label NAME
 *      [--ei duration 15] [--ei warmup 2] [--es scenes list,layers,...] [--es orientation portrait]
 * When a run finishes: JSON in getExternalFilesDir(), logcat "TsvBench: DONE file=<path>".
 */
public class MainActivity extends Activity {
    private static final int REQ = 1;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ArrayDeque<String> queue = new ArrayDeque<>();
    private final List<JSONObject> runResults = new ArrayList<>();
    private boolean running;
    private String current;
    private String label = "manual";
    private String orientation = "portrait";
    private int warmupMs = 2000, durationMs = 15000;
    private long runStartMs;
    private TextView status, table;
    private final List<Button> buttons = new ArrayList<>();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        setContentView(buildUi());
        if (savedInstanceState == null) handleIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    private void handleIntent(Intent i) {
        if (i == null || !i.getBooleanExtra("autorun", false)) return;
        if (running) {
            Log.w(Bench.TAG, "autorun ignored: a run is already in progress");
            return;
        }
        String l = i.getStringExtra("label");
        label = (l == null || l.isEmpty()) ? "autorun" : l;
        durationMs = 1000 * i.getIntExtra("duration", 15);
        warmupMs = 1000 * i.getIntExtra("warmup", 2);
        String o = i.getStringExtra("orientation");
        if (o != null) orientation = o;
        SceneActivity.applyOrientation(this, orientation);
        List<String> ids = new ArrayList<>();
        String sc = i.getStringExtra("scenes");
        if (sc == null || sc.isEmpty()) {
            for (Bench.Scene s : Bench.SCENES) ids.add(s.id);
        } else {
            for (String s : sc.split(",")) if (Bench.find(s.trim()) != null) ids.add(s.trim());
        }
        Log.i(Bench.TAG, "AUTORUN label=" + label + " scenes=" + String.join(",", ids)
                + " duration_ms=" + durationMs + " warmup_ms=" + warmupMs);
        // Let the launch animation and first layout settle before the first scene.
        main.postDelayed(() -> startRun(ids), 1500);
    }

    private View buildUi() {
        ScrollView sv = new ScrollView(this);
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        l.setPadding(pad, pad, pad, pad);
        sv.addView(l);
        sv.setOnApplyWindowInsetsListener((v, insets) -> {
            android.graphics.Insets b = insets.getInsets(WindowInsets.Type.systemBars());
            v.setPadding(b.left, b.top, b.right, b.bottom);
            return WindowInsets.CONSUMED;
        });

        TextView title = new TextView(this);
        title.setText("TsvBench");
        title.setTextSize(28);
        l.addView(title);

        status = new TextView(this);
        status.setTextSize(13);
        status.setText(buildInfo());
        l.addView(status);

        Button all = new Button(this);
        all.setText("Run all");
        all.setOnClickListener(v -> {
            label = "manual";
            List<String> ids = new ArrayList<>();
            for (Bench.Scene s : Bench.SCENES) ids.add(s.id);
            startRun(ids);
        });
        l.addView(all, new LinearLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT));
        buttons.add(all);

        for (Bench.Scene s : Bench.SCENES) {
            Button b = new Button(this);
            b.setText(s.title);
            b.setOnClickListener(v -> {
                label = "manual-" + s.id;
                List<String> ids = new ArrayList<>();
                ids.add(s.id);
                startRun(ids);
            });
            l.addView(b, new LinearLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT));
            buttons.add(b);
        }

        table = new TextView(this);
        table.setTypeface(Typeface.MONOSPACE);
        table.setTextSize(11);
        table.setTextIsSelectable(true);
        table.setPadding(0, dp(12), 0, 0);
        l.addView(table);
        return sv;
    }

    private String buildInfo() {
        Display d = getDisplay();
        return Build.DISPLAY + "\nAndroid " + Build.VERSION.RELEASE + " (SDK " + Build.VERSION.SDK_INT
                + ")  " + (d != null ? String.format(Locale.US, "%.1f Hz", d.getRefreshRate()) : "")
                + "\nwarm-up " + warmupMs / 1000 + " s, measure " + durationMs / 1000 + " s per scene";
    }

    private void startRun(List<String> ids) {
        if (running || ids.isEmpty()) return;
        running = true;
        runResults.clear();
        queue.clear();
        queue.addAll(ids);
        runStartMs = System.currentTimeMillis();
        for (Button b : buttons) b.setEnabled(false);
        table.setText("");
        runNext();
    }

    private void runNext() {
        current = queue.poll();
        if (current == null) {
            finishRun();
            return;
        }
        Bench.Scene s = Bench.find(current);
        status.setText("Running " + s.title + " ...");
        Log.i(Bench.TAG, "START scene=" + s.id);
        Intent i = new Intent(this, s.cls);
        i.putExtra(Bench.EXTRA_SCENE, s.id);
        i.putExtra(Bench.EXTRA_WARMUP_MS, warmupMs);
        i.putExtra(Bench.EXTRA_DURATION_MS, durationMs);
        i.putExtra(Bench.EXTRA_ORIENTATION, orientation);
        i.addFlags(Intent.FLAG_ACTIVITY_NO_ANIMATION);
        startActivityForResult(i, REQ);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ || current == null) return;
        JSONObject r = Bench.take(current);
        if (r == null) {
            r = new JSONObject();
            try {
                r.put("scene", current);
                r.put("error", "no result (scene closed early?)");
            } catch (JSONException ignored) {
            }
        }
        runResults.add(r);
        Log.i(Bench.TAG, logLine(r));
        table.setText(formatTable(runResults));
        current = null;
        // Short pause so the previous window is gone and the system settles.
        main.postDelayed(this::runNext, 1000);
    }

    private void finishRun() {
        running = false;
        for (Button b : buttons) b.setEnabled(true);
        String path = null;
        try {
            JSONObject root = new JSONObject();
            root.put("tool", "TsvBench");
            root.put("version", 1);
            root.put("label", label);
            SimpleDateFormat iso = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ", Locale.US);
            root.put("time", iso.format(new Date(runStartMs)));
            root.put("time_ms", runStartMs);
            JSONObject b = new JSONObject();
            b.put("display", Build.DISPLAY);
            b.put("fingerprint", Build.FINGERPRINT);
            b.put("model", Build.MODEL);
            b.put("release", Build.VERSION.RELEASE);
            b.put("sdk", Build.VERSION.SDK_INT);
            b.put("incremental", Build.VERSION.INCREMENTAL);
            root.put("build", b);
            Display d = getDisplay();
            if (d != null) Stats.put(root, "refresh_hz", d.getRefreshRate());
            root.put("warmup_ms", warmupMs);
            root.put("duration_ms", durationMs);
            root.put("orientation", orientation);
            JSONArray arr = new JSONArray();
            for (JSONObject r : runResults) arr.put(r);
            root.put("scenes", arr);

            File dir = getExternalFilesDir(null);
            if (dir == null) dir = getFilesDir();
            SimpleDateFormat ts = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US);
            File f = new File(dir, "results-" + ts.format(new Date(runStartMs)) + ".json");
            try (FileOutputStream out = new FileOutputStream(f)) {
                out.write(root.toString(2).getBytes(StandardCharsets.UTF_8));
            }
            path = f.getAbsolutePath();
        } catch (Exception e) {
            Log.e(Bench.TAG, "writing results failed", e);
        }
        status.setText(buildInfo() + "\nlabel " + label + "\nsaved: " + path);
        table.setText(formatTable(runResults));
        Log.i(Bench.TAG, "DONE file=" + path);
    }

    // ---- formatting ------------------------------------------------------------------

    private static double num(JSONObject o, String path) {
        Object cur = o;
        for (String k : path.split("\\.")) {
            if (!(cur instanceof JSONObject)) return Double.NaN;
            cur = ((JSONObject) cur).opt(k);
        }
        return cur instanceof Number ? ((Number) cur).doubleValue() : Double.NaN;
    }

    /** One key=value line per scene, for scripts. */
    static String logLine(JSONObject r) {
        StringBuilder sb = new StringBuilder("RESULT scene=").append(r.optString("scene"));
        String[][] keys = {
            {"frames", "frames"}, {"fps", "fps"},
            {"p50", "total_ms.p50"}, {"p90", "total_ms.p90"}, {"p95", "total_ms.p95"},
            {"p99", "total_ms.p99"}, {"max", "total_ms.max"},
            {"jank_pct", "jank_pct"}, {"over33_pct", "over33_pct"},
            {"over_deadline_pct", "over_deadline_pct"},
            {"missed_vsyncs", "missed_vsyncs"}, {"frame_gaps_missed", "frame_gaps_missed_vsyncs"},
            {"gpu_p50", "gpu_ms.p50"}, {"gpu_p90", "gpu_ms.p90"}, {"gpu_p99", "gpu_ms.p99"},
            {"draw_p50", "draw_ms.p50"}, {"sync_p50", "sync_ms.p50"},
            {"raf_p50", "extra.raf.p50"}, {"raf_p90", "extra.raf.p90"}, {"raf_p99", "extra.raf.p99"},
            {"raf_over16_pct", "extra.raf.over16_pct"}, {"raf_over33_pct", "extra.raf.over33_pct"},
            {"surface_a_fps", "extra.surface_a_fps"},
            {"video_rendered", "extra.rendered"}, {"video_dropped_late", "extra.dropped_late"},
            {"video_dropped_comp", "extra.dropped_compositor"}, {"video_fps", "extra.render_fps"},
        };
        for (String[] k : keys) {
            double v = num(r, k[1]);
            if (!Double.isNaN(v)) sb.append(' ').append(k[0]).append('=').append(Stats.f2(v));
        }
        if (r.has("error")) sb.append(" error=\"").append(r.optString("error")).append('"');
        return sb.toString();
    }

    static String formatTable(List<JSONObject> rs) {
        StringBuilder sb = new StringBuilder();
        sb.append(String.format(Locale.US, "%-7s %5s %5s %5s %5s %5s %6s %6s %5s %6s%n",
                "scene", "fps", "p50", "p90", "p99", "max", "jank%", ">33%", "miss", "gpu50"));
        for (JSONObject r : rs) {
            sb.append(String.format(Locale.US, "%-7s %5s %5s %5s %5s %5s %6s %6s %5s %6s%n",
                    r.optString("scene"),
                    Stats.f1(num(r, "fps")), Stats.f1(num(r, "total_ms.p50")),
                    Stats.f1(num(r, "total_ms.p90")), Stats.f1(num(r, "total_ms.p99")),
                    Stats.f1(num(r, "total_ms.max")), Stats.f1(num(r, "jank_pct")),
                    Stats.f1(num(r, "over33_pct")), fmtInt(num(r, "missed_vsyncs")),
                    Stats.f1(num(r, "gpu_ms.p50"))));
            JSONObject e = r.optJSONObject("extra");
            if (e != null && e.has("raf")) {
                sb.append(String.format(Locale.US,
                        "        rAF fps %s p50 %s p90 %s p99 %s >16.7 %s%% >25 %s%% >33 %s%%%n",
                        Stats.f1(num(e, "raf.fps")), Stats.f1(num(e, "raf.p50")),
                        Stats.f1(num(e, "raf.p90")), Stats.f1(num(e, "raf.p99")),
                        Stats.f1(num(e, "raf.over16_pct")), Stats.f1(num(e, "raf.over25_pct")),
                        Stats.f1(num(e, "raf.over33_pct"))));
            }
            if (e != null && e.has("rendered")) {
                sb.append(String.format(Locale.US,
                        "        video %s fps, rendered %s, late-drop %s, comp-drop %s, dec %s%n",
                        Stats.f1(num(e, "render_fps")), fmtInt(num(e, "rendered")),
                        fmtInt(num(e, "dropped_late")), fmtInt(num(e, "dropped_compositor")),
                        e.optString("decoder")));
            }
            if (e != null && e.has("surface_a_fps")) {
                sb.append("        SurfaceView A ").append(Stats.f1(num(e, "surface_a_fps")))
                        .append(" fps\n");
            }
            if (r.has("error")) sb.append("        error: ").append(r.optString("error")).append('\n');
        }
        sb.append("\nfps/p*/max = FrameMetrics total frame time (ms) of the scene window\n")
                .append("jank% = frames > 16.7 ms, >33% = frames > 33.4 ms\n")
                .append("miss = missed vsyncs (Choreographer gaps >= 1.5 refresh periods)\n");
        return sb.toString();
    }

    private static String fmtInt(double v) {
        return Double.isNaN(v) ? "-" : String.valueOf(Math.round(v));
    }

    private int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}

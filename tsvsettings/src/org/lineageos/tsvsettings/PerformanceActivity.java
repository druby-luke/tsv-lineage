/*
 * SPDX-License-Identifier: Apache-2.0
 */
package org.lineageos.tsvsettings;

import android.os.Bundle;
import android.os.SystemProperties;

import androidx.preference.PreferenceFragmentCompat;
import androidx.preference.TwoStatePreference;

import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity;

/** Performance mode switch: vendor init applies the CPU settings when the property changes. */
public class PerformanceActivity extends CollapsingToolbarBaseActivity {

    static final String PROP_PERF = "persist.sys.tsv.perf_mode";

    static boolean isOn() {
        return SystemProperties.getBoolean(PROP_PERF, false);
    }

    static void set(boolean on) {
        SystemProperties.set(PROP_PERF, on ? "1" : "0");
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState == null) {
            getSupportFragmentManager().beginTransaction()
                    .replace(com.android.settingslib.collapsingtoolbar.R.id.content_frame,
                            new PerformanceFragment())
                    .commit();
        }
    }

    public static class PerformanceFragment extends PreferenceFragmentCompat {
        @Override
        public void onCreatePreferences(Bundle savedInstanceState, String rootKey) {
            setPreferencesFromResource(R.xml.performance, rootKey);
            TwoStatePreference sw = findPreference("perf_mode");
            if (sw == null) return;
            sw.setChecked(isOn());
            sw.setOnPreferenceChangeListener((p, value) -> {
                set((Boolean) value);
                return true;
            });
        }

        @Override
        public void onResume() {
            super.onResume();
            // The quick settings tile may have changed it meanwhile.
            TwoStatePreference sw = findPreference("perf_mode");
            if (sw != null) sw.setChecked(isOn());
        }
    }
}

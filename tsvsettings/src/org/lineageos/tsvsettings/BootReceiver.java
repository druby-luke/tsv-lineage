/*
 * SPDX-License-Identifier: Apache-2.0
 */

package org.lineageos.tsvsettings;

import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.provider.Settings;
import android.util.Log;

/**
 * Once per device: turn on Accessibility > Color and motion > Remove animations (window,
 * transition and animator duration scale 0). Animations cost a lot of CPU and GPU time on this
 * hardware. Applied once, also on devices updated from an older build; turning animations back on
 * in Settings is kept, because the marker stops it from running again.
 */
public class BootReceiver extends BroadcastReceiver {
    private static final String TAG = "TsvSettings";
    private static final String MARKER = "tsv_remove_animations_default_applied";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) return;
        ContentResolver cr = context.getContentResolver();
        if (Settings.Global.getInt(cr, MARKER, 0) == 1) return;
        Settings.Global.putFloat(cr, Settings.Global.WINDOW_ANIMATION_SCALE, 0f);
        Settings.Global.putFloat(cr, Settings.Global.TRANSITION_ANIMATION_SCALE, 0f);
        Settings.Global.putFloat(cr, Settings.Global.ANIMATOR_DURATION_SCALE, 0f);
        Settings.Global.putInt(cr, MARKER, 1);
        Log.i(TAG, "Remove animations turned on (first boot default)");
    }
}

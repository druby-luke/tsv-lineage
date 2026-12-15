/*
 * SPDX-License-Identifier: Apache-2.0
 */
package org.lineageos.tsvsettings;

import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** Quick settings tile for the same switch as the Performance settings page. */
public class PerformanceTileService extends TileService {

    @Override
    public void onStartListening() {
        update();
    }

    @Override
    public void onClick() {
        PerformanceActivity.set(!PerformanceActivity.isOn());
        update();
    }

    private void update() {
        Tile tile = getQsTile();
        if (tile == null) return;
        boolean on = PerformanceActivity.isOn();
        tile.setState(on ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.setSubtitle(getString(on ? R.string.perf_tile_on : R.string.perf_tile_off));
        tile.updateTile();
    }
}

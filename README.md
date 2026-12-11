> **Fork by [druby-luke](https://github.com/druby-luke), branch `b64`.** Based on [salaman/tsv-lineage](https://github.com/salaman/tsv-lineage) `main` c16e311 (includes upstream's hardware UBWC on Adreno 506, QSEED2 RGB scaling, VP8/VP9 decode and the merged PRs up to #37), with LineageOS 24.0 locked at 2026-12-05 (the December 2026 security fixes LineageOS had merged by then; the displayed patch level stays 2026-11-01 until LineageOS bumps it). Changes compared to upstream:
> - **Upstream UBWC measured** (upstream fe4486d; since c16e311 enabled by the driver itself when the kernel reports the A506 UBWC mode, no property): same build, UBWC on vs off: WebView test page +16 % fps (page rate +12 %), GPU time per frame 12-30 % lower, app launches 3-5 % faster, display output pixel-identical. Upstream kernel patches come first (up to 0078 and 0080); ours are 0079 and 0081-0086 (0082 backs GEM objects with a huge-page tmpfs mount, 0086 fixes that mount helper's failure path; 0085 fixes the HS400 re-tune on sdhci-msm, which failed with or without CQE; with CQE that cost writes after a data error).
> - **Open PRs at salaman, review versions** (each also on its own `pr/<name>-v2` branch): Mesa `0024` (small colour-restore batches in sysmem, A506 only, #27), `0025` (Gallium HUD on Android, #28), `0026` (UBWC for internal RGBA8 render targets, #29), `0027` (BO sub-allocation heaps, #31), `0028` (submit thread, #32); kernel `0079` (CPU latency request while the GPU is powered, value from the board DT `qcom,pm-qos-active-latency`, #30), `0081` + `0085` (eMMC CQE on the msm8953 SDCC v4 and the HS400 re-tune fix, #38), `0082` + `0086` (huge-page tmpfs for GEM objects, #41); kconfig `CONFIG_CGROUP_FAVOR_DYNMODS=y` (no RCU grace period on cgroup_mutex during app start, #44); frameworks/base `0002` and `dalvik.vm.usap_pool_enabled=true` (USAP pool, #40).
> - **LineageOS lock 2026-12-05** (offered upstream as PR #23): `manifests/locked.xml` regenerated (86 projects moved). Two upstream patches dropped because LineageOS fixed the same thing (ffmpeg codec xml, unanchored flash LED rule); the others rebased.
> - **Mic-mute button and camera slider as power button**, configurable in Settings > System > Buttons: `buttons/tsv-buttons` service (uinput KEY_POWER, EPOLLWAKEUP), `tsvsettings/`, `sepolicy/tsv_buttons.te`, kernel patch `0083` (gpio-keys `wakeup-source`). Opening the slider no longer launches the camera app.
> - **Adreno 506 on a single GPU ring** (kernel `0084`, no preemption) against CP opcode lockups (PR #11 closed upstream; kept here).
> - **Hardware composer**: layers that no plane can take are composed on the GPU on their own instead of the whole frame (drm_hwcomposer `0007`). The QSEED2 scaler is upstream's (kernel 0075-0077, drm_hwcomposer 0005/0006).
> - **Memory and I/O**: MGLRU on, BFQ I/O scheduler for the eMMC (background I/O priorities take effect), a few unused desktop kernel features off (`kconfigs/thinksmart.config`, `config/init.thinksmart.rc`).
> - **Settings in single pane in portrait**, two-pane only in landscape. (PR #6)
> - **Remove animations on by default** (Settings > Accessibility; applied once at first boot by ThinkSmartSettings, the user can turn animations back on), **no blur** (`ro.surface_flinger.supports_background_blur=0`)
> - **Performance mode** (Settings > ThinkSmart and a Quick Settings tile): CPU kept at its top clock with the performance governor; off = schedutil.
> - **Auto-rotate off by default**, **Aperture** camera app added, **LineageOS Updater removed** (no OTA server), **print service off** (`android.software.print` not declared, print apps not built; PR #20, kept in this kiosk fork only)
> - `system_server` and Settings compiled with `speed` at build time, `pm.dexopt.install=speed`; `pstore.compress=none` on the kernel command line

# ThinkSmart View: mainline LineageOS

Unofficial device tree for **Lenovo ThinkSmart View CD-18781Y**.
Standard Android `repo`, `lunch` and `m`; no separate build system.

## Status

LineageOS 24.0 / Android 17 with msm8953-mainline Linux 7.3 develop.
Boots to the Android UI with root ADB.

| Hardware / feature | Status |
|---|---|
| Display and backlight | Working |
| Touchscreen and single-tap screen wake | Working |
| GPU acceleration | Working |
| Wi-Fi | Working |
| Bluetooth LE scanning | Working |
| Audio streaming and microphone capture | Working |
| Ambient-light and proximity sensor readings | Working |
| Accelerometer | Working |
| Thermal sensors | Working |
| RTC | Working |
| Internal storage | Working |
| Hardware AVC/H.264 decoding | Up to 1920×1088 at 60 fps or 1280×720 at 136 fps, 40 Mb/s |
| Hardware HEVC/H.265 Main decoding | Up to 1920×1088 at 50 fps or 1280×720 at 90 fps, 20 Mb/s |
| Hardware VP8 and VP9 Profile 0 decoding | Up to 1920×1088 (or portrait), 90 fps, 100 Mb/s |
| Camera | Working (S5KC505A) |
| Full system suspend | Not working |

OTA installation is not supported. This is an experimental userdebug build
with enforcing SELinux and verified boot disabled. The inherited userdebug
`su` and `backuptool` domains remain permissive.

The security patch level shown in Settings is the string LineageOS sets for
the branch. The build contains the LineageOS sources at the revisions in the
[locked manifest](manifests/locked.xml), which can already include fixes from a
later bulletin before LineageOS updates that string.

Known issue: on the first boot after a clean install, Wi-Fi can fail to come up
(no `wlan0`, the Wi-Fi switch cannot be turned on). Reboot once; it does not
recur on later boots. See [FLASHING.md](FLASHING.md#first-boot).

## Contents and requirements

| Item | Location / requirement |
|---|---|
| Device build definitions | Root `*.mk` and `Android.bp` |
| Runtime configuration and firmware lists | `config/` |
| Batteryless health HAL and device tests | `health/` |
| Platform / mainline sources | LineageOS `lineage-24.0`; exact revisions in the [locked manifest](manifests/locked.xml) |
| Community kernel configuration | `upstream/xiaomi-mainline` Git submodule |
| Changes to upstream projects | `patches/<Android project path>/0001-description.patch` |
| Private firmware | 29 files; recorded checksum sets per stock release in [`config/firmware-*.sha256`](config/); not distributed |
| Build host | x86-64 Linux; dependencies in [Dockerfile](Dockerfile); budget **350 GiB free** |
| Installation | Stock GPT and working [EDL](https://github.com/bkerler/edl) setup; see [FLASHING.md](FLASHING.md) |

## Build

Follow [BUILDING.md](BUILDING.md) for source setup, firmware extraction,
Android and lk2nd builds, wipe-image generation, and flashable-image preparation.

## Installation

**EDL partition writes only.** lk2nd fastboot writes have reported success while
incomplete. Fastboot is for identification or RAM recovery, not installation.

See [FLASHING.md](FLASHING.md) for initial installation, data-preserving updates,
and recovery factory-reset behavior. A generic physical `boot.img`
contains signed lk2nd in its first 512 KiB and the Android payload after it;
the Android build's bare `boot.img` is **not** directly EDL-flashable.

Updates write matching boot/system/vendor images and preserve userdata, cache
and OEM (`/metadata`). Clean installation additionally writes fresh prepared
userdata/cache/metadata images, **erasing user data and Android metadata**.
Both preserve GPT, aboot, persist and radio firmware. OTA ZIP installation is
not supported.

## Crash logs

Ramoops uses 1 MiB of reserved RAM to retain crash records and the kernel
console across warm reboots, **not cold resets or power loss**. Kernel panics
request a warm reboot after 10 seconds; the hardware watchdog can also reset a
hung system.

The GPU watchdog handles a narrower failure: after a one-minute startup grace
period, it requests a warm reboot if MSM reports the same stalled ring and
fences for at least 25 seconds. It saves the ring and fence numbers in
`/data/vendor/thinksmart_gpu_watchdog/last_reboot` before rebooting. That file
also prevents another automatic GPU reboot until the monitor sees 15 minutes
without a hangcheck report. The regular hardware watchdog is unchanged.

Collect logs after an unexpected reboot, before rebooting again:

```sh
adb root
adb wait-for-device
adb pull /sys/fs/pstore crash-pstore
adb shell dumpsys dropbox --print SYSTEM_LAST_KMSG > last-kmsg.txt
adb unroot
```

Android also archives the console tail in `SYSTEM_LAST_KMSG`. These are
diagnostic logs, not a full memory dump; a hard lockup may leave only the last
console messages. Keep collected logs private.

## Source credits and licensing

External Android/kernel projects are synced with Android `repo`, not copied
here. Patch mailboxes carry authorship, source references, base revisions and
local adaptation notes; preserve upstream authors and signoffs when rebasing.

| Material | Source / licensing |
|---|---|
| TAS5782M codec and RCA converter | Felix Kaechele's support for the kernel's `tas2781` driver; source references in the kernel patch headers and [tools/README.md](tools/README.md) |
| Xiaomi kernel configuration | [android_device_xiaomi_mi89xx-mainline](https://github.com/LineageOS/android_device_xiaomi_mi89xx-mainline); pinned by the Git submodule; upstream notices apply |
| ath10k firmware encoder | Origin and ISC license in [tools/README.md](tools/README.md) and the script's original notice |
| libcamera and Android camera adapter | [Upstream libcamera](https://github.com/libcamera-org/libcamera), [TI Android integration](https://git.ti.com/cgit/android/external-libcamera/), and [Alessandro Fontana's Android fixes](https://github.com/alessandro-fontana/android_external_libcamera); original source notices retained |
| Android AIDL provider and GPU build integration | [Raspberry Vanilla](https://github.com/raspberry-vanilla/android_external_libcamera) and [haretic](https://github.com/haretic/android_external_libcamera); original source notices retained |
| S5KC505A helper, LSC/statistics and calibration conversion | Mei Tao's work distributed by [rickx/ubuntu-thinksmart](https://github.com/rickx/ubuntu-thinksmart/tree/6f5b14928a873d171e1deddb5edbdc6967c86aa2/sources/camera) and [jethac's Lenovo sensor-library decode](https://github.com/jethac/lenovo-thinksmart-view/blob/fe9c0a58a1a2b7c4893f2ff76ff5c0b90206d458/streams/camera/s5kc505a-sensor-lib-decode.txt); detailed provenance and limitations in the sensor patch; no proprietary-library redistribution rights asserted |

Unless otherwise noted, independently authored integration code, support scripts
and documentation are licensed under the [Apache License, Version 2.0](LICENSE).
Third-party code and derived modifications, including patch contents, retain
their applicable upstream licenses and notices. GPL text is in
[LICENSES/GPL-2.0.txt](LICENSES/GPL-2.0.txt). This license does not grant rights
to redistribute proprietary firmware.

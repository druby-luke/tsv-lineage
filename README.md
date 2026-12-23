# LineageOS for Lenovo ThinkSmart View

An unofficial LineageOS 24.0 (Android 17) port for the Lenovo ThinkSmart View
CD-18781Y, using the msm8953-mainline Linux 7.3 development kernel. It builds
with Android's standard `repo`, `lunch`, and `m` tools.

## Status

The experimental userdebug build boots to the Android UI with root ADB.
Verified boot is disabled. SELinux is enforcing, with the inherited
`su` and `backuptool` domains permissive.

Working hardware:

- Display, backlight, touchscreen, and single-tap wake
- GPU acceleration, camera, and hardware video decoding (H.264, H.265 Main,
  VP8, and VP9 Profile 0; see the [codec limits](config/media_codecs_c2.xml))
- Wi-Fi and Bluetooth LE scanning
- Audio playback and microphone capture
- Ambient light, proximity, accelerometer, and thermal sensors
- RTC and internal storage

Full system suspend does not work.

## Build and install

- [Build the images](docs/building.md). Proprietary firmware is not included.
- [Install or update over EDL](docs/flashing.md). OTA updates are not supported.

There's also an [experimental web-based EDL flasher](https://tsv.chrs.pw/)
([source code](https://github.com/salaman/tsv-flasher)).

## Repository contents

- The root `*.mk` files and `Android.bp` define the Android device build.
  [`config/`](config/) holds runtime configuration and firmware checksums.
- The [locked manifest](manifests/locked.xml) pins the Android and kernel
  sources. [`patches/`](patches/) holds patch queues by Android project path.
  [`kconfigs/`](kconfigs/) and the `upstream/xiaomi-mainline` submodule supply
  kernel configuration.
- Device-specific code includes the [batteryless health HAL](health/),
  [Fluence audio](audio/fluence/README.md), and the [GPU watchdog](watchdog/).
  See [crash logs](docs/crash-logs.md) for what to collect after a reboot.

## Source credits and licensing

Patch mailboxes record authorship, source references, base revisions and local
adaptations. Preserve upstream authors and signoffs when rebasing.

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

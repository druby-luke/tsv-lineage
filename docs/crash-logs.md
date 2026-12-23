# Collecting crash logs

Collect these logs after an unexpected reboot, before rebooting again:

```sh
adb root
adb wait-for-device
adb pull /sys/fs/pstore crash-pstore
adb shell dumpsys dropbox --print SYSTEM_LAST_KMSG > last-kmsg.txt
adb unroot
```

Ramoops retains crash records and the kernel console in RAM across warm
reboots, but not across cold resets or power loss. Android archives the
console tail in `SYSTEM_LAST_KMSG`. These logs are not a full memory dump;
a hard lockup may leave only the last console messages. Keep the logs private.

The GPU watchdog requests a warm reboot for a sustained GPU stall. It records
the stalled ring and fence numbers in
`/data/vendor/thinksmart_gpu_watchdog/last_reboot` before rebooting. That file
also serves as a guard against repeated automatic GPU reboots. The watchdog's
timing and rearm rules are in [`watchdog/Watchdog.h`](../watchdog/Watchdog.h).

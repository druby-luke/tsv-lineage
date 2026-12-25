// SPDX-License-Identifier: Apache-2.0
/*
 * Runs in the recovery before anything is written.
 *
 * The stock boot loader write-protects devinfo until the next reset of the eMMC. The eMMC protects groups of 8 MiB, so
 * the start of the system partition is protected too, and an update package hangs on its first write.
 *
 * This helper only CHECKS and reports. When the start of system is protected it shows a clear error before any
 * sideload write. It never writes misc and never restarts. The protection reads as power-on type (CMD31 type 2):
 * a plain restart does not clear it (measured on the device); per the eMMC spec a power-on protection clears at an
 * eMMC reset (spec expectation, not measured here), and the stock boot loader sets the protection again on every
 * start that is not a recovery start. The group reads free in a recovery that the stock boot loader starts
 * directly (project measurements).
 */
#include <fcntl.h>
#include <linux/hdreg.h>
#include <linux/mmc/ioctl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define DISK "/dev/block/mmcblk0"
#define SYSTEM "/dev/block/by-name/system"
#define MMC_SEND_WRITE_PROT_TYPE 31
/* From linux/mmc/core.h, not exported: PRESENT | CRC | OPCODE (R1), ADTC command. */
#define FLAGS_R1_ADTC ((1 << 0) | (1 << 2) | (1 << 4) | (1 << 5))

static void klog(const char *text) {
    int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);

    if (fd < 0) return;
    dprintf(fd, "emmc_wp_guard: %s\n", text);
    close(fd);
}

/* First sector of the system partition on the disk, 0 when unknown. */
static uint32_t system_start() {
    struct hd_geometry geo = {};
    int fd = open(SYSTEM, O_RDONLY | O_CLOEXEC);

    if (fd < 0) return 0;
    if (ioctl(fd, HDIO_GETGEO, &geo)) geo.start = 0;
    close(fd);
    return geo.start;
}

/* 1 protected, 0 free, -1 not known. */
static int is_protected(uint32_t sector) {
    uint8_t reply[8] = {};
    struct mmc_ioc_cmd cmd = {};
    int fd = open(DISK, O_RDONLY | O_CLOEXEC), ret;

    if (fd < 0) return -1;
    cmd.opcode = MMC_SEND_WRITE_PROT_TYPE;
    cmd.arg = sector;
    cmd.flags = FLAGS_R1_ADTC;
    cmd.blksz = sizeof(reply);
    cmd.blocks = 1;
    mmc_ioc_cmd_set_data(cmd, reply);
    ret = ioctl(fd, MMC_IOC_CMD, &cmd);
    close(fd);
    /* Two bits per group; the group of the given sector is in the lowest two bits of the last byte. */
    return ret ? -1 : (reply[7] & 3) != 0;
}

/* Show lines on every channel the recovery has: kmsg, the console and a file readable over adb. */
static void report(const char *lines[], size_t count) {
    int fd;
    size_t i;

    for (i = 0; i < count; i++) {
        klog(lines[i]);
        dprintf(STDOUT_FILENO, "emmc_wp_guard: %s\n", lines[i]);
        dprintf(STDERR_FILENO, "emmc_wp_guard: %s\n", lines[i]);
    }
    fd = open("/tmp/emmc_wp_guard.txt", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd >= 0) {
        for (i = 0; i < count; i++)
            dprintf(fd, "%s\n", lines[i]);
        close(fd);
    }
}

int main() {
    static const char *protected_lines[] = {
        "system partition start is WRITE-PROTECTED by the boot loader",
        "an adb sideload update will HANG on its first write while this is on",
        "do not sideload now: a plain restart does NOT clear this protection",
        "the group reads free in a recovery that the stock boot loader starts directly",
    };
    static const char *unreadable_lines[] = {
        "cannot read the write protection of the system partition start",
        "do not sideload until this is verified: an update can hang on its first write",
    };
    uint32_t sector = system_start();
    int state = sector ? is_protected(sector) : -1;

    if (state < 0) {
        report(unreadable_lines, sizeof(unreadable_lines) / sizeof(unreadable_lines[0]));
        return 2;
    }
    if (state == 1) {
        report(protected_lines, sizeof(protected_lines) / sizeof(protected_lines[0]));
        return 1;
    }
    /* Free: one kmsg line so "ran and free" is visible, and no stale warning file left behind. */
    unlink("/tmp/emmc_wp_guard.txt");
    klog("system partition start is writable");
    return 0;
}

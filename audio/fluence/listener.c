// SPDX-License-Identifier: GPL-2.0-only
#define LOG_TAG "thinksmart-fluence"
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

#include <cutils/properties.h>
#include <log/log.h>

#include "thinksmart-listener.h"

#define SCALAR(method, in, out) ((method) << 24 | (in) << 16 | (out) << 8)
#define STD_HANDLE 0x100
#define FIRST_FILE 0x200
#define FILE_COUNT 8
#define MAX_READ (1024 * 1024)

enum {
    RPC_FAILED = 1,
    RPC_UNSUPPORTED = 0x14,
    RPC_OUT_OF_HANDLES = 0x2d,
    RPC_NO_FILE = 0x45,
    RPC_NO_HANDLE = 0x46,
    RPC_BAD_SIZE = 0x4d,
    RPC_OPEN_FAILED = 0x57,
    RPC_CLOSE_FAILED = 0x5a,
    RPC_READ_FAILED = 0x5c,
    RPC_SEEK_FAILED = 0x61,
    RPC_BAD_ARGS = 0x71,
};

struct fast_invoke {
    uint32_t handle, scalar;
    uint64_t args;
};

struct stream {
    FILE *file;
    uint32_t size;
};

struct argument {
    size_t size;
    const uint8_t *bytes;
};

struct message {
    struct argument in[5];
    size_t out[2];
    uint8_t *reply[2];
    size_t reply_size;
};

static int root;
static unsigned int std_refs;
static struct stream streams[FILE_COUNT];
static uint8_t reply[TSV_ADSP_RESPONSE_CAPACITY];

_Static_assert(sizeof(struct fast_invoke) == 16, "invoke ABI");
_Static_assert(sizeof(struct tsv_adsp_exchange) == 288, "listener ABI");

static uint32_t word(const uint8_t *src)
{
    uint32_t value;
    memcpy(&value, src, sizeof(value));
    return le32toh(value);
}

static void put32(uint8_t *dst, uint32_t value)
{
    value = htole32(value);
    memcpy(dst, &value, sizeof(value));
}

static void put64(uint8_t *dst, uint64_t value)
{
    value = htole64(value);
    memcpy(dst, &value, sizeof(value));
}

/* Reverse RPC aligns nonempty input and output buffers independently. */
static bool decode(const struct tsv_adsp_callback *cb, struct message *m)
{
    size_t inputs = (cb->sc >> 16) & 255, outputs = (cb->sc >> 8) & 255;
    size_t cursor = 0;

    if ((cb->sc & 255) || !cb->ctx || cb->len > sizeof(cb->data) ||
        inputs > 5 || outputs > 2)
        return false;
    for (size_t i = 0; i < inputs; ++i) {
        if (cursor + 4 > cb->len)
            return false;
        size_t size = word(cb->data + cursor);
        cursor += 4;
        if (size)
            cursor = (cursor + 7) & ~(size_t)7;
        if (cursor > cb->len || size > cb->len - cursor)
            return false;
        m->in[i] = (struct argument){ size, cb->data + cursor };
        cursor += size;
    }
    if (cursor + 4 * outputs != cb->len)
        return false;
    for (size_t i = 0; i < outputs; ++i) {
        size_t start = m->reply_size;
        size_t size = word(cb->data + cursor + 4 * i);
        size_t payload = start + 4;
        if (size)
            payload = (payload + 7) & ~(size_t)7;
        if (payload > sizeof(reply) || size > sizeof(reply) - payload)
            return false;
        m->out[i] = size;
        m->reply[i] = reply + payload;
        m->reply_size = payload + size;
        memset(reply + start, 0, m->reply_size - start);
        put32(reply + start, (uint32_t)size);
    }
    return true;
}

static bool is_string(const struct argument *arg)
{
    return arg->size && memchr(arg->bytes, '\0', arg->size) == arg->bytes + arg->size - 1;
}

static bool equals(const struct argument *arg, const char *text)
{
    return arg->size == strlen(text) + 1 && !memcmp(arg->bytes, text, arg->size);
}

static unsigned int open_module(const struct message *m, bool with_env)
{
    static const struct {
        const char *name, *absolute;
        uint32_t size;
    } modules[] = {
        { "fluence_voiceplus_module.so.1", "/dsp/fluence_voiceplus_module.so.1", 149584 },
        { "mmecns_module.so.1", "/dsp/mmecns_module.so.1", 552568 },
    };
    size_t strings = with_env ? 4 : 2;
    const struct argument *requested = &m->in[with_env ? 3 : 1];

    if (m->in[0].size != 4 * strings || m->out[0] != 4)
        return RPC_BAD_ARGS;
    for (size_t i = 0; i < strings; ++i) {
        if (m->in[i + 1].size != word(m->in[0].bytes + 4 * i) ||
            !is_string(&m->in[i + 1]))
            return RPC_BAD_ARGS;
    }
    if (!equals(&m->in[strings], "rb") && !equals(&m->in[strings], "r"))
        return RPC_UNSUPPORTED;
    if (with_env && (!equals(&m->in[2], ";") ||
                     !equals(&m->in[1], "ADSP_LIBRARY_PATH")))
        return RPC_NO_FILE;
    for (size_t i = 0; i < sizeof(modules) / sizeof(modules[0]); ++i) {
        const char *name = modules[i].name;
        if (!equals(requested, name) && !equals(requested, modules[i].absolute))
            continue;
        size_t slot = 0;
        while (slot < FILE_COUNT && streams[slot].file)
            ++slot;
        if (slot == FILE_COUNT)
            return RPC_OUT_OF_HANDLES;
        int fd = openat(root, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd < 0)
            return errno == ENOENT ? RPC_NO_FILE : RPC_OPEN_FAILED;
        struct stat st;
        if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != modules[i].size) {
            close(fd);
            return RPC_OPEN_FAILED;
        }
        FILE *file = fdopen(fd, "rb");
        if (!file) {
            close(fd);
            return RPC_OPEN_FAILED;
        }
        streams[slot] = (struct stream){ .file = file, .size = modules[i].size };
        put32(m->reply[0], FIRST_FILE + (uint32_t)slot);
        ALOGI("Serving %s", name);
        return 0;
    }
    return RPC_NO_FILE;
}

static unsigned int file_call(const struct tsv_adsp_callback *cb, const struct message *m)
{
    if (cb->sc == SCALAR(19, 5, 1) || cb->sc == SCALAR(0, 3, 1))
        return open_module(m, cb->sc == SCALAR(19, 5, 1));
    if (m->in[0].size < 4)
        return RPC_BAD_ARGS;
    uint32_t id = word(m->in[0].bytes);
    if (id < FIRST_FILE || id - FIRST_FILE >= FILE_COUNT)
        return RPC_NO_HANDLE;
    struct stream *stream = &streams[id - FIRST_FILE];
    FILE *file = stream->file;
    if (!file)
        return RPC_NO_HANDLE;
    switch (cb->sc) {
    case SCALAR(3, 1, 0): {
        if (m->in[0].size != 4)
            return RPC_BAD_ARGS;
        int status = fclose(file);
        *stream = (struct stream){0};
        return status ? RPC_CLOSE_FAILED : 0;
    }
    case SCALAR(4, 1, 2): {
        if (m->in[0].size != 8 || m->out[0] != 8 || m->out[1] > MAX_READ ||
            m->out[1] != word(m->in[0].bytes + 4))
            return RPC_BAD_SIZE;
        size_t count = fread(m->reply[1], 1, m->out[1], file);
        if (ferror(file))
            return RPC_READ_FAILED;
        put32(m->reply[0], (uint32_t)count);
        put32(m->reply[0] + 4, feof(file) != 0);
        return 0;
    }
    case SCALAR(8, 1, 1):
    case SCALAR(12, 1, 1): {
        if (m->in[0].size != 4 || m->out[0] != 4)
            return RPC_BAD_ARGS;
        off_t value = cb->sc == SCALAR(8, 1, 1) ? ftello(file) : feof(file) != 0;
        if (value < 0 || value > INT32_MAX)
            return RPC_FAILED;
        put32(m->reply[0], (uint32_t)value);
        return 0;
    }
    case SCALAR(9, 1, 0): {
        if (m->in[0].size != 12)
            return RPC_BAD_ARGS;
        uint32_t whence = word(m->in[0].bytes + 8);
        if (whence > SEEK_END)
            return RPC_BAD_ARGS;
        return fseeko(file, (int32_t)word(m->in[0].bytes + 4), (int)whence) ?
            RPC_SEEK_FAILED : 0;
    }
    case SCALAR(10, 1, 1):
        if (m->in[0].size != 4 || m->out[0] != 8)
            return RPC_BAD_ARGS;
        put64(m->reply[0], stream->size);
        return 0;
    default:
        return RPC_UNSUPPORTED;
    }
}

static unsigned int dispatch(const struct tsv_adsp_callback *cb, struct message *m)
{
    if (!decode(cb, m))
        return RPC_BAD_ARGS;
    if (cb->handle == 0 && cb->sc == SCALAR(0, 2, 2)) {
        if (m->in[0].size != 8 || m->out[0] != 8 || m->out[1] != 255 ||
            word(m->in[0].bytes) != m->in[1].size ||
            word(m->in[0].bytes + 4) != m->out[1])
            return RPC_BAD_ARGS;
        if (!equals(&m->in[1], "apps_std"))
            return RPC_UNSUPPORTED;
        ++std_refs;
        put32(m->reply[0], STD_HANDLE);
        return 0;
    }
    if (cb->handle == 0 && cb->sc == SCALAR(1, 1, 2)) {
        if (m->in[0].size != 8 || m->out[0] != 4 || m->out[1] != 255 ||
            word(m->in[0].bytes + 4) != m->out[1])
            return RPC_BAD_ARGS;
        if (!std_refs || word(m->in[0].bytes) != STD_HANDLE)
            return RPC_NO_HANDLE;
        --std_refs;
        return 0;
    }
    if (cb->handle != STD_HANDLE || !std_refs)
        return RPC_UNSUPPORTED;
    return file_call(cb, m);
}

static int invoke(int fd, uint32_t handle, uint32_t scalar, const void *args)
{
    struct fast_invoke request = { handle, scalar, (uintptr_t)args };
    int status = ioctl(fd, _IOWR('R', 3, struct fast_invoke), &request);
    if (status < 0)
        ALOGE("FastRPC handle=%#x scalar=%#x: %s", handle, scalar, strerror(errno));
    else if (status)
        ALOGE("FastRPC handle=%#x scalar=%#x returned %#x", handle, scalar, status);
    return status;
}

int main(void)
{
    root = open("/vendor/firmware/thinksmart/fluence",
                O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    struct statvfs mount;
    if (root < 0 || fstatvfs(root, &mount) || !(mount.f_flag & ST_RDONLY)) {
        ALOGE("Expected packaged Fluence firmware on a read-only vendor partition");
        return 1;
    }
    int fd = open("/dev/thinksmart-adsp-listener", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || ioctl(fd, _IO('R', 4))) {
        ALOGE("FastRPC attach: %s", strerror(errno));
        return 1;
    }
    uint32_t handle = 0;
    if (invoke(fd, 3, SCALAR(3, 0, 0), NULL) ||
        invoke(fd, 0, SCALAR(0, 2, 2), &handle) ||
        invoke(fd, handle, 0, NULL))
        return 1;
    if (property_set("vendor.thinksmart.fluence.ready", "true")) {
        ALOGE("Could not publish Fluence listener readiness");
        return 1;
    }
    ALOGI("FastRPC listener registered");

    struct tsv_adsp_exchange exchange = { .response = (uintptr_t)reply };
    while (!invoke(fd, 3, SCALAR(4, 2, 2), &exchange)) {
        struct message message = {0};
        exchange.status = dispatch(&exchange.callback, &message);
        exchange.response_len = exchange.status ? 0 : (uint32_t)message.reply_size;
    }
    return 1;
}

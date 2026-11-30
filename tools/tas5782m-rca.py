#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Convert a TAS5782M register-pair DSP blob into a tas2781 RCA firmware file.

The input is a flat stream of (register, value) byte pairs as found in the
vendor kernel source (tas5872m.h). Register 0x00 selects the page and
register 0x7f on page 0 selects the book. Register 0x7f on any other page is
plain data (usually the last byte of a coefficient).

The output is the "RCA" format parsed by sound/soc/codecs/tas2781-fmwlib.c
(tasdevice_rca_parser). It follows the layout TI uses for its TAS58xx RCA
files and contains two profiles:

  0 "music" - the default profile, run every time the speaker path powers
              up and down:
                PRE_POWER_UP  leave standby while muted
                PRE_SHUTDOWN  mute, standby
  1 "init"  - run once by the driver, on the first stream:
                PRE_POWER_UP  clock setup (PLL from SCLK, no MCLK),
                              the vendor DSP configuration, right channel
                              volume follows the left one

Writes to the coefficient RAM only take effect while the I2S clocks are
running and the DSP is in normal operation (SLAA737B, appendix B.1), so the
init profile cannot run before the first stream. The coefficients are kept
in standby, so it only has to run once.

Usage:
  tas5782m-rca.py build <regpairs.bin> <out RCA.bin>
  tas5782m-rca.py dump  <RCA.bin>
"""

import argparse
import struct
import sys

CMD_SING_W = 0x1
CMD_BURST = 0x2
CMD_DELAY = 0x3
CMD_FIELD_W = 0x4

BLK_COEFF = 1
BLK_POST_POWER_UP = 2
BLK_PRE_SHUTDOWN = 3
BLK_PRE_POWER_UP = 4
BLK_POST_SHUTDOWN = 5
BLK_NAMES = {
    BLK_COEFF: "COEFF",
    BLK_POST_POWER_UP: "POST_POWER_UP",
    BLK_PRE_SHUTDOWN: "PRE_SHUTDOWN",
    BLK_PRE_POWER_UP: "PRE_POWER_UP",
    BLK_POST_SHUTDOWN: "POST_SHUTDOWN",
}

RCA_VERSION = 0x105  # >= 0x105: each profile carries a 64-byte name
DRV_FW_VERSION = 0x101
TASDEVICE_DEVICE_SUM = 8
TASDEVICE_CONFIG_SUM = 64

# Book 0 / page 0 registers (TAS5782M datasheet, SLASEG8A)
REG_PAGE = 0x00
REG_BOOK = 0x7F
REG_POWER = 0x02      # DSPR (bit 7) | RQST (bit 4) | RQPD (bit 0)
REG_MUTE = 0x03       # RQML (bit 4) | RQMR (bit 0)
REG_PLL_REF = 0x0D    # SREF (bit 4): 1 = PLL reference is SCLK
REG_ERR_DET = 0x25    # IDSK (bit 4) | IDCH (bit 3): ignore MCLK / MCLK halt
REG_DAC_ROUTE = 0x2A  # AUPL/AUPR: route L/R data to the DACs
REG_VOL_CTRL = 0x3C   # PCTL: 01 = right channel volume follows the left
REG_VOL_L = 0x3D      # digital volume, 0x30 = 0 dB (chip default)
REG_VOL_R = 0x3E


def parse_regpairs(data):
    """Turn a regpair stream into (book, page, reg, value) writes."""
    if len(data) % 2:
        raise ValueError("regpair blob has an odd length")
    book = page = 0
    writes = []
    for i in range(0, len(data), 2):
        reg, val = data[i], data[i + 1]
        if reg == REG_PAGE:
            page = val
            continue
        if reg == REG_BOOK and page == 0:
            book = val
            continue
        writes.append((book, page, reg, val))
    return writes


class Block:
    def __init__(self, blk_type):
        self.type = blk_type
        self.subblocks = []
        self._singles = []

    def _flush(self):
        if self._singles:
            payload = b"".join(bytes(w) for w in self._singles)
            self.subblocks.append(
                struct.pack(">BBH", 0, CMD_SING_W, len(self._singles)) + payload)
            self._singles = []

    def write(self, book, page, reg, val):
        self._singles.append((book, page, reg, val))

    def burst(self, book, page, reg, values):
        assert len(values) % 4 == 0 and len(values) > 0
        self._flush()
        self.subblocks.append(
            struct.pack(">BBHBBBB", 0, CMD_BURST, len(values), book, page, reg, 0)
            + bytes(values))

    def delay(self, ms):
        self._flush()
        self.subblocks.append(struct.pack(">BBH", 0, CMD_DELAY, ms))

    def writes(self, writes):
        """Add writes, coalescing contiguous DSP (book != 0) runs into bursts."""
        i = 0
        while i < len(writes):
            book, page, reg, _ = writes[i]
            j = i + 1
            while (j < len(writes) and writes[j][0] == book
                   and writes[j][1] == page and writes[j][2] == reg + (j - i)):
                j += 1
            run = writes[i:j]
            nburst = (len(run) // 4) * 4 if book != 0 else 0
            if nburst:
                self.burst(book, page, reg, [w[3] for w in run[:nburst]])
            for w in run[nburst:]:
                self.write(*w)
            i = j

    def pack(self):
        self._flush()
        body = b"".join(self.subblocks)
        # dev_idx 0 = all devices; yram checksum unused for RCA blocks
        return struct.pack(">BBHII", 0, self.type, 0, len(body),
                           len(self.subblocks)) + body


def build_profile(name, blocks):
    raw = name.encode()
    if len(raw) >= 64:
        raise ValueError("profile name too long")
    out = raw.ljust(64, b"\0") + struct.pack(">I", len(blocks))
    for blk in blocks:
        out += blk.pack()
    return out


def build_rca(writes):
    music_pu = Block(BLK_PRE_POWER_UP)
    # Give the I2S clocks, started just before, time to settle.
    music_pu.delay(5)
    music_pu.write(0, 0, REG_POWER, 0x00)

    music_sd = Block(BLK_PRE_SHUTDOWN)
    music_sd.write(0, 0, REG_MUTE, 0x11)
    music_sd.write(0, 0, REG_POWER, 0x10)

    init_pu = Block(BLK_PRE_POWER_UP)
    init_pu.write(0, 0, REG_POWER, 0x10)
    init_pu.write(0, 0, REG_MUTE, 0x11)
    init_pu.write(0, 0, REG_DAC_ROUTE, 0x00)
    # No MCLK on this board: PLL from SCLK, ignore MCLK errors.
    init_pu.write(0, 0, REG_ERR_DET, 0x18)
    init_pu.write(0, 0, REG_PLL_REF, 0x10)
    # Leave standby with the DSP still in reset and let the PLL lock before
    # DSPR is released by the vendor configuration.
    init_pu.write(0, 0, REG_POWER, 0x80)
    init_pu.delay(10)
    # The init profile runs on the first stream, after userspace may already
    # have set the volume. Leave the volume registers alone so the mixer
    # level survives; the vendor value is the chip default (0 dB).
    # Keep both channels soft-muted until the playback DAI starts.
    writes = [w for w in writes
              if w[:3] not in ((0, 0, REG_VOL_L), (0, 0, REG_VOL_R),
                               (0, 0, REG_MUTE))]
    # The vendor blob resets the DSP, starts it again (DSPR = 0) and then
    # writes the coefficients. Wait at least 103 FS periods after the DSP
    # start before programming them (SLAA737B, appendix B.1).
    start = writes.index((0, 0, REG_POWER, 0x00))
    init_pu.writes(writes[:start + 1])
    init_pu.delay(5)
    init_pu.writes(writes[start + 1:])
    # The driver exposes a single volume control on the left channel.
    init_pu.write(0, 0, REG_VOL_CTRL, 0x01)

    configs = [build_profile("music", [music_pu, music_sd]),
               build_profile("init", [init_pu])]

    hdr_len = 4 + 4 + 4 + 4 + 4 + 4 + TASDEVICE_DEVICE_SUM + 4 \
        + 4 * TASDEVICE_CONFIG_SUM
    total = hdr_len + sum(len(c) for c in configs)
    sizes = [len(c) for c in configs] + [0] * (TASDEVICE_CONFIG_SUM - len(configs))
    devs = bytes([1] + [0] * (TASDEVICE_DEVICE_SUM - 1))
    body = b"".join(configs)
    hdr = struct.pack(">IIIII", total, 0, RCA_VERSION, DRV_FW_VERSION, 0)
    # plat_type, dev_family, reserved, ndev
    hdr += struct.pack(">BBBB", 1, 0, 0, 1) + devs
    hdr += struct.pack(">I", len(configs))
    hdr += struct.pack(">%dI" % TASDEVICE_CONFIG_SUM, *sizes)
    assert len(hdr) == hdr_len
    # The kernel does not verify the checksum; store a simple one anyway.
    out = bytearray(hdr + body)
    struct.pack_into(">I", out, 4, sum(out[8:]) & 0xFFFFFFFF)
    return bytes(out)


def dump_rca(data, f=sys.stdout):
    be32 = lambda o: struct.unpack_from(">I", data, o)[0]
    img, cks, ver, drv = be32(0), be32(4), be32(8), be32(12)
    print("img_sz %d (file %d) checksum 0x%08x version 0x%x drv 0x%x"
          % (img, len(data), cks, ver, drv), file=f)
    o = 20
    plat, fam, _, ndev = data[o:o + 4]
    o += 4 + TASDEVICE_DEVICE_SUM
    print("plat %d family %d ndev %d" % (plat, fam, ndev), file=f)
    ncfg = be32(o)
    o += 4
    sizes = [be32(o + 4 * i) for i in range(TASDEVICE_CONFIG_SUM)]
    o += 4 * TASDEVICE_CONFIG_SUM
    if img != len(data) or img - sum(sizes) != o:
        print("!! header sizes inconsistent", file=f)
    for c in range(ncfg):
        end = o + sizes[c]
        name = ""
        if ver >= 0x105:
            name = data[o:o + 64].split(b"\0")[0].decode(errors="replace")
            o += 64
        nblk = be32(o)
        o += 4
        print("profile %d '%s': %d blocks" % (c, name, nblk), file=f)
        for _ in range(nblk):
            dev, typ = data[o], data[o + 1]
            size, nsub = be32(o + 4), be32(o + 8)
            o += 12
            print("  block dev %d %s, %d bytes, %d subblocks"
                  % (dev, BLK_NAMES.get(typ, typ), size, nsub), file=f)
            p, bend = o, o + size
            for _ in range(nsub):
                cmd = data[p + 1]
                if cmd == CMD_SING_W:
                    n = struct.unpack_from(">H", data, p + 2)[0]
                    q = p + 4
                    for _ in range(n):
                        print("    w  b%02x p%02x r%02x = %02x" % tuple(data[q:q + 4]),
                              file=f)
                        q += 4
                    p = q
                elif cmd == CMD_BURST:
                    n = struct.unpack_from(">H", data, p + 2)[0]
                    b, pg, r = data[p + 4:p + 7]
                    vals = data[p + 8:p + 8 + n]
                    for k, v in enumerate(vals):
                        print("    bw b%02x p%02x r%02x = %02x" % (b, pg, r + k, v),
                              file=f)
                    p += 8 + n
                elif cmd == CMD_DELAY:
                    print("    delay %d ms"
                          % struct.unpack_from(">H", data, p + 2)[0], file=f)
                    p += 4
                elif cmd == CMD_FIELD_W:
                    print("    f  mask %02x b%02x p%02x r%02x = %02x"
                          % (data[p + 3], *data[p + 4:p + 8]), file=f)
                    p += 8
                else:
                    print("    !! unknown subblock type %d" % cmd, file=f)
                    break
            if p != bend:
                print("  !! block size mismatch (%d != %d)" % (p, bend), file=f)
            o = bend
        if o != end:
            print("!! profile size mismatch", file=f)
            o = end


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="convert a regpair blob to an RCA file")
    b.add_argument("regpairs")
    b.add_argument("output")
    d = sub.add_parser("dump", help="decode an RCA file to text")
    d.add_argument("rca")
    args = ap.parse_args()

    if args.cmd == "build":
        with open(args.regpairs, "rb") as fh:
            writes = parse_regpairs(fh.read())
        rca = build_rca(writes)
        with open(args.output, "wb") as fh:
            fh.write(rca)
        print("%s: %d bytes from %d register writes"
              % (args.output, len(rca), len(writes)))
    else:
        with open(args.rca, "rb") as fh:
            dump_rca(fh.read())


if __name__ == "__main__":
    main()

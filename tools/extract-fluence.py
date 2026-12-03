#!/usr/bin/env python3
"""Extract and verify private Lenovo firmware for ThinkSmart Fluence."""

import argparse
import hashlib
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

DEVICE = 41
RATE = 48000
APP = 0x11132
TOPOLOGY = 0x10F74
AUDPROC_SIZE = 7428
AUDPROC_SHA256 = "e36270788c59171a2bb4fef99e002edc636f8101950be01bea3bfce8ac248c80"
AUDPROC_NAME = "recognition-audproc.bin"
ACDB_DIR = "/etc/acdbdata/MTP"
ACDB_PATH = f"{ACDB_DIR}/MTP_Handset_cal.acdb"
VOIP_TX, VOIP_RX = 43, 14
VOIP_FEATURE = 0
FIRMWARE_DIR = "thinksmart/fluence"
STOCK_HINT = (
    "Use a raw Lenovo stock vendor image with --stock-dsp "
    "(verified releases: CD-18781Y.200628.084 and CD-18781Y.210507.111)."
)
HEXAGON_DIGESTS = {
    "fluence_voiceplus_module.so.1": "07c762969e7e10fcacf4003fc521b7bebe094e56a548780dd9b7760e40b485f1",
    "mmecns_module.so.1": "293e2d683cf42cb12dac065982bbd5145bcb290d25b5225715249b434eedd210",
}
# The factory ARM32 libaudcal query outputs for TX 43 / RX 14, 48 kHz, feature set 0.
VOIP_DIGESTS = {
    "voip-cvp-device.bin": "556dbdeff19d78fec56d1b07c7888840994db3af5149ea60a1c89fc778858021",
    "voip-cvp-static.bin": "34a801ebb9c2016d41ecf62f742a262f6a5d0ee9fa0c110b8475b7f851e36086",
    "voip-cvp-dynamic.bin": "8ba9dba920840b57d8625cd3548ea907f63f41fcf9dad955de36f05cb593a27c",
    "voip-cvs-static.bin": "37c4ffad2ff7e92c26026bf08eadf61d680976f81d3e0430e4b47900bafd3f4a",
    "voip-cvp-static.cols": "54f0bd35716cf904a6bb3cd6710b74f8913874a887d9272a048112752af175c1",
    "voip-cvp-dynamic.cols": "49a80cb2fa67a7fe258e91390f973c01764765d9e9f399245cd86b48c5ca5ef1",
    "voip-cvs-static.cols": "54f0bd35716cf904a6bb3cd6710b74f8913874a887d9272a048112752af175c1",
}
FIRMWARE_DIGESTS = {
    **HEXAGON_DIGESTS,
    AUDPROC_NAME: AUDPROC_SHA256,
    **VOIP_DIGESTS,
}


class MissingImageFile(ValueError):
    pass


def take(data, offset, size):
    if offset + size > len(data):
        raise ValueError(f"Truncated data at offset {offset:#x} (size {size})")
    return data[offset:offset + size]


def block(data, offset, item_size):
    count, = struct.unpack("<I", take(data, offset, 4))
    return take(data, offset + 4, count * item_size)


def chunks(data, kind=b"AVDB"):
    if data[:8] != b"QCMSNDDB" or data[16:24] != kind + b"\0\0\0\0":
        raise ValueError(f"Expected a Lenovo MTP {kind.decode('ascii')} container")
    size, stored_size = struct.unpack("<II", take(data, 24, 8))
    if size != stored_size or size != len(data) - 32:
        raise ValueError("Unsupported or truncated ACDB container")
    result = {}
    offset = 32
    while offset < len(data):
        name, size = struct.unpack("<8sI", take(data, offset, 12))
        if name in result:
            raise ValueError(f"Duplicate ACDB chunk {name!r}")
        result[name] = take(data, offset + 12, size)
        offset += 12 + size
    return result


def rows(data, width, offset=0, *, whole=False):
    items = block(data, offset, 4 * width)
    if whole and len(data) != offset + 4 + len(items):
        raise ValueError("Unexpected ACDB lookup layout")
    return struct.iter_unpack(f"<{width}I", items)


def lookup(data, key, width):
    matches = [row[len(key):] for row in rows(data, width, whole=True)
               if row[:len(key)] == key]
    if len(matches) != 1:
        raise ValueError(f"Expected one ACDB match for {key}, found {len(matches)}")
    return matches[0]


def extract_audproc(database):
    tables = chunks(database)
    pool = tables[b"DATAPOOL"]
    offset, = lookup(tables[b"DPROPLUT"], (DEVICE, 0x113AD), 3)
    properties = block(pool, offset, 1)
    topologies = [topology for app, topology in struct.iter_unpack("<II", properties)
                  if app == APP]
    if topologies != [TOPOLOGY]:
        raise ValueError("The recognition route does not select the ThinkSmart Fluence topology")

    cdf, cdo = lookup(tables[b"ACGILUT0"], (DEVICE, RATE, APP), 5)
    definitions = block(tables[b"ACGICDFT"], cdf, 8)
    offsets = block(tables[b"ACGICDOT"], cdo, 4)
    if not offsets or len(definitions) != 2 * len(offsets):
        raise ValueError("Mismatched AUDPROC definitions and offsets")

    output = bytearray()
    for (module, parameter), (offset,) in zip(
        struct.iter_unpack("<II", definitions), struct.iter_unpack("<I", offsets)
    ):
        payload = block(pool, offset, 1)
        if not payload or len(payload) > 0xFFFF or len(payload) % 4:
            raise ValueError(f"Invalid parameter size for {module:#x}/{parameter:#x}")
        output.extend(struct.pack("<IIHH", module, parameter, len(payload), 0))
        output.extend(payload)
    if len(output) != AUDPROC_SIZE or hashlib.sha256(output).hexdigest() != AUDPROC_SHA256:
        raise ValueError("AUDPROC does not match the verified ThinkSmart recognition calibration")
    return output


def u32s(*values):
    return struct.pack(f"<{len(values)}I", *values)


def voice_parameters(tables, prefix, cdf, cdo):
    definitions = list(rows(tables[prefix + b"CDFT"], 2, cdf))
    offsets = [offset for offset, in rows(tables[prefix + b"CDOT"], 1, cdo)]
    if len(definitions) != len(offsets):
        raise ValueError(f"Mismatched {prefix.decode('ascii')} definitions and offsets")
    return definitions, offsets


def voice_device_config(tables):
    pair = (VOIP_TX, VOIP_RX)
    cdf, cdo = lookup(tables[b"VDPILUT0"], pair, 4)
    definitions, offsets = voice_parameters(tables, b"VDPI", cdf, cdo)
    output = bytearray()
    for (module, parameter), offset in zip(definitions, offsets):
        data = block(tables[b"DATAPOOL"], offset, 1)
        if len(data) % 4:
            raise ValueError(f"Unaligned voice device parameter {module:#x}/{parameter:#x}")
        output.extend(u32s(module, parameter, len(data)) + data)
    # ACDB_CMD_GET_VOC_PROC_DEVICE_CFG appends TX then RX ACDB IDs.
    output.extend(u32s(0x130B0, 0x130B5, 4, VOIP_TX, 0x130B0, 0x130B1, 4, VOIP_RX))
    return output


def voice_proc_rows(tables, prefix, key, width):
    offsets_at, conditions_at = lookup(tables[prefix + b"LUT0"], key, len(key) + 2)
    conditions = list(rows(tables[prefix + b"CVD0"], width, conditions_at))
    offsets = list(rows(tables[prefix + b"OFST"], 2, offsets_at))
    if not conditions or len(conditions) != len(offsets):
        raise ValueError(f"Mismatched {prefix.decode('ascii')} conditions and offsets")
    return [condition + offset for condition, offset in zip(conditions, offsets)]


def serialize_voice_table(tables, prefix, entries):
    lut = bytearray(u32s(len(entries)))
    definitions, offsets, pool = bytearray(), bytearray(), bytearray()
    definition_map, offset_map, pool_map = {}, {}, {}
    for entry in entries:
        cdf, cdo = entry[-2:]
        parameters, data_offsets = voice_parameters(tables, prefix, cdf, cdo)
        if cdf not in definition_map:
            definition_map[cdf] = len(definitions)
            definitions.extend(u32s(len(parameters), *(word for pair in parameters for word in pair)))
        if cdo not in offset_map:
            offset_map[cdo] = len(offsets)
            resolved = []
            # CVD deduplicates by source offset in first-use order, not by payload contents.
            for offset in data_offsets:
                if offset not in pool_map:
                    pool_map[offset] = len(pool)
                    data = block(tables[b"DATAPOOL"], offset, 1)
                    padding = -len(data) % 4
                    pool.extend(u32s(len(data) + padding) + data + bytes(padding))
                resolved.append(pool_map[offset])
            offsets.extend(u32s(len(resolved), *resolved))
        lut.extend(u32s(*entry[:-2], definition_map[cdf], offset_map[cdo]))
    return u32s(1, 0) + b"".join(u32s(len(section)) + section
                                for section in (lut, definitions, offsets, pool))


def voice_columns(dynamic=False):
    # Column ID and fallback value for the ACDB per-vocoder registration ABI.
    columns = [(0x11350, 0x1135E), (0x11352, 0), (0x11351, 0)]
    if dynamic:
        columns.append((0x11358, 0xFFFFFFFF))
    columns += [(0x13082, 0x13085), (0x13083, 0x13085), (0x13081, 0x10FC0), (0x13084, 0x1308A)]
    return u32s(len(columns), *(word for column, default in columns
                                for word in (column, 0x1135C, default)))


def extract_voip(speaker, global_db):
    speaker, global_db = chunks(speaker), chunks(global_db, b"GCDB")
    pair = (VOIP_TX, VOIP_RX)
    static = voice_proc_rows(speaker, b"VPST", pair + (RATE, RATE), 7)
    dynamic = voice_proc_rows(speaker, b"VPDY", pair + (VOIP_FEATURE,), 8)
    stream = list(rows(global_db[b"VST2LUT0"], 9, whole=True))
    columns = voice_columns()
    return {
        "voip-cvp-device.bin": voice_device_config(speaker),
        "voip-cvp-static.bin": serialize_voice_table(speaker, b"VPST", static),
        "voip-cvp-dynamic.bin": serialize_voice_table(speaker, b"VPDY", dynamic),
        "voip-cvs-static.bin": serialize_voice_table(global_db, b"VST2", stream),
        "voip-cvp-static.cols": columns,
        "voip-cvp-dynamic.cols": voice_columns(dynamic=True),
        "voip-cvs-static.cols": columns,
    }


def read_image(image, name):
    data = subprocess.run(
        ["debugfs", "-R", f"cat {name}", str(image.resolve(strict=True))],
        capture_output=True, check=True,
    ).stdout
    if not data:
        raise MissingImageFile(f"{name} is missing or empty in {image}")
    return data


def verify(name, data):
    if hashlib.sha256(data).hexdigest() != FIRMWARE_DIGESTS[name]:
        raise ValueError(f"{name} does not match the verified ThinkSmart Fluence firmware")
    return data


def packaged_payloads(vendor):
    payloads, missing = {}, []
    for name in FIRMWARE_DIGESTS:
        try:
            payloads[name] = verify(name, read_image(vendor, f"/firmware/{FIRMWARE_DIR}/{name}"))
        except MissingImageFile:
            if name not in VOIP_DIGESTS:
                raise
            missing.append(name)
    if missing:
        if len(missing) == len(VOIP_DIGESTS):
            raise ValueError(f"{vendor} contains recognition-only Fluence firmware. {STOCK_HINT}")
        raise ValueError(f"{vendor} has incomplete VoIP firmware ({', '.join(missing)}). {STOCK_HINT}")
    return payloads


def stock_payloads(vendor, dsp):
    payloads = {name: verify(name, read_image(dsp, f"/{name}")) for name in HEXAGON_DIGESTS}
    payloads[AUDPROC_NAME] = extract_audproc(read_image(vendor, ACDB_PATH))
    try:
        voip = extract_voip(
            read_image(vendor, f"{ACDB_DIR}/MTP_Speaker_cal.acdb"),
            read_image(vendor, f"{ACDB_DIR}/MTP_Global_cal.acdb"),
        )
        payloads.update({name: verify(name, voip[name]) for name in VOIP_DIGESTS})
    except (KeyError, ValueError, struct.error) as error:
        raise ValueError(f"Cannot extract stock VoIP calibration from {vendor}: {error}. {STOCK_HINT}") from error
    return payloads


def install_firmware(vendor, firmware, dsp=None):
    if not firmware.is_dir():
        raise ValueError(f"Run extract-firmware.sh before adding Fluence to {firmware}")
    output = firmware / FIRMWARE_DIR
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Refusing to replace {output}. Move it aside before re-extracting Fluence.")

    payloads = packaged_payloads(vendor) if dsp is None else stock_payloads(vendor, dsp)

    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".fluence-", dir=output.parent) as temp:
        staged = Path(temp) / "firmware"
        staged.mkdir(mode=0o700)
        for name, data in payloads.items():
            path = staged / name
            path.write_bytes(data)
            path.chmod(0o600)
        staged.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vendor", type=Path, help="Raw stock or a vendor image with the full verified Fluence firmware")
    parser.add_argument("firmware", type=Path, help="Firmware directory from extract-firmware.sh")
    parser.add_argument("--stock-dsp", type=Path, help="Stock DSP image (adspso.bin or a dsp partition dump)")
    args = parser.parse_args()
    try:
        output = install_firmware(args.vendor, args.firmware, args.stock_dsp)
    except (OSError, KeyError, ValueError, struct.error, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Could not extract Fluence firmware: {error}\n")
    print(f"Extracted verified Fluence firmware to {output}")


if __name__ == "__main__":
    main()

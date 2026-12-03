#!/usr/bin/env python3
"""Extract and verify private Lenovo firmware for ThinkSmart Fluence."""

import argparse
import hashlib
import struct
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

DEVICE = 41
RATE = 48000
APP = 0x11132
TOPOLOGY = 0x10F74
AUDPROC_SIZE = 7428
AUDPROC_SHA256 = "e36270788c59171a2bb4fef99e002edc636f8101950be01bea3bfce8ac248c80"
AUDPROC_NAME = "recognition-audproc.bin"
ACDB_PATH = "/etc/acdbdata/MTP/MTP_Handset_cal.acdb"
FIRMWARE_DIR = "thinksmart/fluence"
FIRMWARE_DIGESTS = {
    "fluence_voiceplus_module.so.1": "07c762969e7e10fcacf4003fc521b7bebe094e56a548780dd9b7760e40b485f1",
    "mmecns_module.so.1": "293e2d683cf42cb12dac065982bbd5145bcb290d25b5225715249b434eedd210",
    AUDPROC_NAME: AUDPROC_SHA256,
}


def take(data, offset, size):
    if offset + size > len(data):
        raise ValueError(f"Truncated data at offset {offset:#x} (size {size})")
    return data[offset:offset + size]


def block(data, offset, item_size):
    count, = struct.unpack("<I", take(data, offset, 4))
    return take(data, offset + 4, count * item_size)


def chunks(data):
    if data[:8] != b"QCMSNDDB" or data[16:24] != b"AVDB\0\0\0\0":
        raise ValueError("Expected a Lenovo MTP AVDB container")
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


def lookup(data, key, width):
    rows = block(data, 0, 4 * width)
    if len(data) != len(rows) + 4:
        raise ValueError(f"Unexpected ACDB lookup layout for {key}")
    matches = [
        row[len(key):] for row in struct.iter_unpack("<" + "I" * width, rows)
        if row[:len(key)] == key
    ]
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


def read_image(image, name):
    data = subprocess.run(
        ["debugfs", "-R", f"cat {name}", str(image.resolve(strict=True))],
        stdout=subprocess.PIPE, check=True,
    ).stdout
    if not data:
        raise ValueError(f"{name} is missing or empty in {image}")
    return data


def install_firmware(vendor, firmware, dsp=None):
    if not firmware.is_dir():
        raise ValueError(f"Run extract-firmware.sh before adding Fluence to {firmware}")
    output = firmware / FIRMWARE_DIR
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Refusing to replace {output}")

    payloads = {}
    for name, digest in FIRMWARE_DIGESTS.items():
        if dsp is None:
            data = read_image(vendor, f"/firmware/{FIRMWARE_DIR}/{name}")
        elif name == AUDPROC_NAME:
            data = extract_audproc(read_image(vendor, ACDB_PATH))
        else:
            data = read_image(dsp, f"/{name}")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{name} does not match the verified ThinkSmart Fluence firmware")
        payloads[name] = data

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
    parser.add_argument("vendor", type=Path, help="Raw stock or Fluence-enabled Android vendor image")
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

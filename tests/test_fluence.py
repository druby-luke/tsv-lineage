import hashlib
import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / "tools/extract-fluence.py"
spec = importlib.util.spec_from_file_location("extract_fluence", path)
fluence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fluence)


def words(*values):
    return struct.pack(f"<{len(values)}I", *values)


def region(data):
    return words(len(data)) + data


def acdb(kind, tables):
    data = b"".join(name + region(chunk) for name, chunk in tables.items())
    return b"QCMSNDDB" + bytes(8) + kind + bytes(4) + words(len(data), len(data)) + data


class VoiceCalibrationTest(unittest.TestCase):
    def setUp(self):
        cvp = (1, 2, 3, 4, 5, 6, 7)
        dynamic = (8, 2, 3, 4, 5, 6, 7, 8)
        cvs = (9, 2, 3, 4, 5, 6, 7)
        self.conditions = cvp, dynamic, cvs
        self.speaker = {
            b"DATAPOOL": region(b"ABCD") + region(b"x") + region(b"x"),
            b"VDPILUT0": words(2, 41, 14, 0xFFFF, 0xFFFF, 43, 14, 0, 0),
            b"VDPICDFT": words(1, 0x20, 0x30),
            b"VDPICDOT": words(1, 0),
            b"VPSTLUT0": words(2, 43, 14, 8000, 48000, 0xFFFF, 0xFFFF, 43, 14, 48000, 48000, 4, 4),
            b"VPSTCVD0": words(0, 3, *cvp, *cvp, *cvp),
            b"VPSTOFST": words(0, 3, 0, 0, 0, 0, 12, 8),
            b"VPSTCDFT": words(1, 0x22, 0x32, 1, 0x24, 0x34),
            b"VPSTCDOT": words(1, 8, 1, 13),
            b"VPDYLUT0": words(2, 43, 14, 0, 0, 0, 43, 14, 1, 0xFFFF, 0xFFFF),
            b"VPDYCVD0": words(1, *dynamic),
            b"VPDYOFST": words(1, 0, 0),
            b"VPDYCDFT": words(1, 0x26, 0x36),
            b"VPDYCDOT": words(1, 0),
        }
        self.global_db = {
            b"DATAPOOL": region(b"PLAY"),
            b"VST2LUT0": words(1, *cvs, 0, 0),
            b"VST2CDFT": words(1, 0x28, 0x38),
            b"VST2CDOT": words(1, 0),
        }

    def extract(self):
        return fluence.extract_voip(acdb(b"AVDB", self.speaker), acdb(b"GCDB", self.global_db))

    def test_selects_speakerphone_and_serializes_deduplicated_cvd_regions(self):
        cvp, dynamic, cvs = self.conditions
        payloads = self.extract()
        self.assertEqual(payloads["voip-cvp-device.bin"], (
            words(0x20, 0x30, 4) + b"ABCD" +
            words(0x130B0, 0x130B5, 4, 43, 0x130B0, 0x130B1, 4, 14)
        ))
        self.assertEqual(payloads["voip-cvp-static.bin"], (
            words(1, 0) + region(words(3, *cvp, 0, 0, *cvp, 0, 0, *cvp, 12, 8)) +
            region(words(1, 0x22, 0x32, 1, 0x24, 0x34)) + region(words(1, 0, 1, 8)) +
            region(region(b"x\0\0\0") * 2)
        ))
        for name, condition, module, parameter, data in (
            ("cvp-dynamic", dynamic, 0x26, 0x36, b"ABCD"),
            ("cvs-static", cvs, 0x28, 0x38, b"PLAY"),
        ):
            self.assertEqual(payloads[f"voip-{name}.bin"], (
                words(1, 0) + region(words(1, *condition, 0, 0)) +
                region(words(1, module, parameter)) + region(words(1, 0)) + region(region(data))
            ))
        static_cols = payloads["voip-cvp-static.cols"]
        dynamic_cols = payloads["voip-cvp-dynamic.cols"]
        self.assertEqual(static_cols, payloads["voip-cvs-static.cols"])
        self.assertEqual(len(static_cols), 4 + 7 * 12)
        self.assertEqual(dynamic_cols, words(8) + static_cols[4:40] +
                         words(0x11358, 0x1135C, 0xFFFFFFFF) + static_cols[40:])

    def test_rejects_mismatched_cvd_indices(self):
        self.speaker[b"VPSTOFST"] = words(0, 1, 0, 0)
        with self.assertRaisesRegex(ValueError, "Mismatched VPST conditions and offsets"):
            self.extract()


class FluenceFirmwareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(directory.cleanup)
        self.firmware = Path(directory.name)
        self.output = self.firmware / fluence.FIRMWARE_DIR
        self.vendor = Path("vendor.img")
        self.dsp = Path("dsp.img")
        self.contents = {name: name.encode() for name in fluence.FIRMWARE_DIGESTS}
        digests = {name: hashlib.sha256(data).hexdigest() for name, data in self.contents.items()}
        self.enterContext(patch.object(fluence, "FIRMWARE_DIGESTS", digests))

    def test_extracts_only_the_verified_packaged_files_without_overwriting(self):
        def read_image(image, name):
            self.assertEqual(image, self.vendor)
            relpath = Path(name).relative_to(Path("/firmware") / fluence.FIRMWARE_DIR)
            return self.contents[str(relpath)]

        with patch.object(fluence, "read_image", side_effect=read_image) as read:
            self.assertEqual(fluence.install_firmware(self.vendor, self.firmware), self.output)
            self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir()}, self.contents)
            with self.assertRaises(FileExistsError):
                fluence.install_firmware(self.vendor, self.firmware)
            self.assertEqual(read.call_count, len(self.contents))

    def test_rejects_bad_calibration_without_staging_a_partial_set(self):
        def read_image(image, name):
            if image == self.dsp:
                return self.contents[Path(name).name]
            self.assertEqual(image, self.vendor)
            self.assertEqual(name, fluence.ACDB_PATH)
            return b"not an ACDB"

        with patch.object(fluence, "read_image", side_effect=read_image):
            with self.assertRaisesRegex(ValueError, "AVDB container"):
                fluence.install_firmware(self.vendor, self.firmware, self.dsp)
        self.assertFalse(self.output.exists())

    def test_rejects_mismatched_library_without_staging_a_partial_set(self):
        with patch.object(fluence, "read_image", return_value=b"wrong library"):
            with self.assertRaisesRegex(ValueError, "does not match"):
                fluence.install_firmware(self.vendor, self.firmware, self.dsp)
        self.assertFalse(self.output.exists())

    def test_explains_migration_for_recognition_only_vendor(self):
        def read_image(_, path):
            name = Path(path).name
            if name in fluence.VOIP_DIGESTS:
                raise fluence.MissingImageFile(name)
            return self.contents[name]

        with patch.object(fluence, "read_image", side_effect=read_image):
            with self.assertRaisesRegex(ValueError, "recognition-only.*raw Lenovo stock vendor image.*--stock-dsp"):
                fluence.install_firmware(self.vendor, self.firmware)
        self.assertFalse(self.output.exists())

    def test_rejects_unverified_packaged_voip_metadata(self):
        def read_image(_, path):
            name = Path(path).name
            return b"wrong columns" if name == "voip-cvp-dynamic.cols" else self.contents[name]

        with patch.object(fluence, "read_image", side_effect=read_image):
            with self.assertRaisesRegex(ValueError, r"voip-cvp-dynamic\.cols does not match"):
                fluence.install_firmware(self.vendor, self.firmware)
        self.assertFalse(self.output.exists())

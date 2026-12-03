import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / "tools/extract-fluence.py"
spec = importlib.util.spec_from_file_location("extract_fluence", path)
fluence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fluence)


class FluenceFirmwareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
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

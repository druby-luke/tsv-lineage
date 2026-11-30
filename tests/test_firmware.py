import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


EXTRACTOR = Path(__file__).resolve().parents[1] / "tools/extract-firmware.sh"
CONVERTER = EXTRACTOR.with_name("tas5782m-rca.py")
SPEAKER_RCA = "qcom/msm8953/lenovo/cd-18781y/tas5782mRCA1.bin"
SPEAKER_REGPAIRS = "tas5728m_dsp_lenovo_cd-18781y.bin"


class FirmwareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="tsv-firmware-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "tools").mkdir()
        (self.root / "config").mkdir()
        self.script = self.root / "tools/extract-firmware.sh"
        shutil.copyfile(EXTRACTOR, self.script)
        shutil.copyfile(CONVERTER, self.root / "tools" / CONVERTER.name)
        self.vendor = self.root / "vendor"
        self.vendor.mkdir()
        self.output = self.root / "extracted"
        self.names = ("adsp.mdt", "qcom/device/a506_zap.mdt")
        self.stock109 = {name: f"stock109:{name}".encode() for name in self.names}
        self.stock084 = {name: f"stock084:{name}".encode() for name in self.names}
        self.regpairs = bytes.fromhex("02 00 7f 8c 00 1e 44 00 45 4c 46 3e 47 a8")
        raw = self.root / "example-regpairs.bin"
        rca = self.root / "example-rca.bin"
        raw.write_bytes(self.regpairs)
        subprocess.run(["python3", str(CONVERTER), "build", str(raw), str(rca)],
                       capture_output=True, check=True)
        self.stock109[SPEAKER_RCA] = self.stock084[SPEAKER_RCA] = rca.read_bytes()
        for manifest, files in (
            ("firmware-CD_18781Y.210228.109.sha256", self.stock109),
            ("firmware-CD_18781Y.200628.084.sha256", self.stock084),
        ):
            (self.root / "config" / manifest).write_text("".join(
                f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                for name, data in files.items()
            ))
        shim = self.root / "tools/debugfs"
        shim.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "from pathlib import Path\n"
            "name = sys.argv[2].removeprefix('cat /firmware/')\n"
            "path = Path(sys.argv[3]) / name\n"
            "if path.is_file():\n"
            "    sys.stdout.buffer.write(path.read_bytes())\n"
        )
        shim.chmod(0o755)
        self.environment = dict(os.environ, PATH=f"{self.root / 'tools'}:{os.environ['PATH']}")

    def populate(self, files):
        for name, data in files.items():
            path = self.vendor / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def extract(self, *flags):
        return subprocess.run(
            ["bash", str(self.script), *flags, "--android-vendor",
             str(self.vendor), str(self.output)],
            text=True, capture_output=True, env=self.environment, check=False,
        )

    def test_both_complete_known_sets_are_recognized(self):
        for profile, files in (
            ("firmware-CD_18781Y.210228.109.sha256", self.stock109),
            ("firmware-CD_18781Y.200628.084.sha256", self.stock084),
        ):
            with self.subTest(profile=profile):
                self.populate(files)
                result = self.extract()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"checksums match {profile}", result.stdout)
                for name, data in files.items():
                    self.assertEqual((self.output / name).read_bytes(), data)
                shutil.rmtree(self.output)

    def test_mixed_set_requires_explicit_override(self):
        files = {self.names[0]: self.stock109[self.names[0]],
                 self.names[1]: self.stock084[self.names[1]],
                 SPEAKER_RCA: self.stock109[SPEAKER_RCA]}
        self.populate(files)
        result = self.extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--allow-unknown", result.stderr)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".tsv-firmware.*")))

        result = self.extract("--allow-unknown")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING: Accepting an unknown firmware set", result.stderr)
        self.assertNotIn("checksums match", result.stdout)
        for name, data in files.items():
            self.assertEqual((self.output / name).read_bytes(), data)
            self.assertEqual((self.vendor / name).read_bytes(), data)

    def test_extracts_calibrated_rca_from_legacy_register_pairs(self):
        files = dict(self.stock109)
        expected = files.pop(SPEAKER_RCA)
        files[SPEAKER_REGPAIRS] = self.regpairs
        self.populate(files)

        result = self.extract()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.output / SPEAKER_RCA).read_bytes(), expected)
        self.assertFalse((self.output / SPEAKER_REGPAIRS).exists())
        self.assertFalse((self.output / ".speaker-regpairs").exists())

    def test_speaker_rca_leaves_unmute_to_the_playback_dai(self):
        raw = self.root / "tuning-with-unmute.bin"
        rca = self.root / "muted-rca.bin"
        raw.write_bytes(self.regpairs + bytes.fromhex("00 00 7f 00 03 00"))
        subprocess.run(["python3", str(CONVERTER), "build", str(raw), str(rca)],
                       capture_output=True, check=True)
        dump = subprocess.check_output(["python3", str(CONVERTER), "dump", str(rca)],
                                       text=True)
        self.assertEqual([line.strip() for line in dump.splitlines() if "b00 p00 r03 =" in line],
                         ["w  b00 p00 r03 = 11", "w  b00 p00 r03 = 11"])

    def test_override_never_accepts_uncalibrated_speaker_tuning(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                files = dict(self.stock109)
                if legacy:
                    files.pop(SPEAKER_RCA)
                    files[SPEAKER_REGPAIRS] = self.regpairs[:-1] + b"\x00"
                else:
                    files[SPEAKER_RCA] = b"wrong tuning"
                (self.vendor / SPEAKER_RCA).unlink(missing_ok=True)
                self.populate(files)

                result = self.extract("--allow-unknown")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Speaker RCA does not match", result.stderr)
                self.assertFalse(self.output.exists())
                self.assertFalse(list(self.root.glob(".tsv-firmware.*")))

    def test_override_does_not_accept_missing_or_empty_files(self):
        for missing in (True, False):
            with self.subTest(missing=missing):
                self.populate(self.stock109)
                path = self.vendor / self.names[1]
                if missing:
                    path.unlink()
                else:
                    path.write_bytes(b"")
                result = self.extract("--allow-unknown")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.output.exists())
                self.assertFalse(list(self.root.glob(".tsv-firmware.*")))


if __name__ == "__main__":
    unittest.main()

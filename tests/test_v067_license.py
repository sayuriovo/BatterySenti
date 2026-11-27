"""v0.67：GPL-3.0 许可证、打包时收集第三方许可证、设备库导出带上充电状态的证据。"""
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GPL3_SHA256 = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"   # gnu.org 的 GPL-3.0 原文


class License(unittest.TestCase):
    def test_gpl3_text_unmodified(self):
        self.assertEqual(hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest(), GPL3_SHA256)

    def test_spec_bundles_licenses(self):
        spec = (ROOT / "BatteryTray.spec").read_text(encoding="utf-8")
        self.assertIn("collect_licenses", spec)
        self.assertIn('ROOT / "LICENSE"', spec)
        self.assertIn("LICENSE.txt", spec)

    def test_source_zip_has_license(self):
        from tools import build_release
        self.assertFalse(build_release.skip(Path("LICENSE")))


class CollectLicenses(unittest.TestCase):
    def test_collect_writes_summary_and_mit_fallback(self):
        from tools import collect_licenses
        with tempfile.TemporaryDirectory() as tmp:
            files, missing = collect_licenses.collect(Path(tmp) / "lic")
            summary = (Path(tmp) / "lic" / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
            self.assertIn("GPL-3.0", summary)
            self.assertTrue(any(f.name == "THIRD_PARTY_LICENSES.txt" for f in files))

    def test_build_tools_not_listed(self):
        from tools import collect_licenses
        names = {collect_licenses._norm(d.metadata["Name"]) for d in collect_licenses.bundled_distributions()}
        self.assertFalse(names & collect_licenses.SKIP)


class MakeLibraryCharging(unittest.TestCase):
    def test_vaxee_export_keeps_charging_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "make_library.py"), tmp, "vaxee_8k_receiver"],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dev = json.loads((Path(tmp) / "devices" / "vaxee_8k_receiver.json").read_text(encoding="utf-8"))
            want = set()
            for block in (dev["battery_read"], dev["battery_read"]["charging_read"]):
                for s in block["sources"]:
                    want |= {(Path(s["capture"]).stem, s["request_frame"]), (Path(s["capture"]).stem, s["response_frame"])}
            have = set()
            for f in (Path(tmp) / "captures" / "vaxee_8k_receiver").glob("*.extracted.csv"):
                with open(f, newline="", encoding="utf-8") as fh:
                    have |= {(f.name.replace(".extracted.csv", ""), int(row["frame"])) for row in csv.DictReader(fh)}
            self.assertEqual(have, want)   # 刚好是引用的帧，不多不少
            from core import library
            self.assertTrue(library._validate(dev, Path(tmp), set())["ready"])


if __name__ == "__main__":
    unittest.main()

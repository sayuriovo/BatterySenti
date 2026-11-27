"""v1.01：版本号从 v0.73-preview 改成 v1.01，以后每次 +0.01。打包脚本拿到的版本文字要是 1.01，不能变成 1.1。"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionFormat(unittest.TestCase):
    def test_version_is_v_major_two_digit_minor(self):
        text = (ROOT / "battery_tray.py").read_text(encoding="utf-8")
        self.assertRegex(re.search(r'VERSION = "([^"]+)"', text).group(1), r"^v\d+\.\d\d$")

    def test_print_version_keeps_leading_zero(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "print_version.py")], capture_output=True, text=True)
        out = r.stdout.strip()
        self.assertRegex(out, r"^\d+\.\d\d$")
        text = (ROOT / "battery_tray.py").read_text(encoding="utf-8")
        self.assertEqual("v" + out, re.search(r'VERSION = "([^"]+)"', text).group(1))

    def test_spec_uses_text_not_ints(self):
        spec = (ROOT / "BatteryTray.spec").read_text(encoding="utf-8")
        self.assertIn('_text = f"{_m.group(1)}.{_m.group(2)}"', spec)


if __name__ == "__main__":
    unittest.main()

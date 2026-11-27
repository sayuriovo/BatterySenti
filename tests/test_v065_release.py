"""v0.65：安装包用到的命令行参数 --autostart on/off、--uninstall --quiet；版本号脚本。"""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app  # noqa: E402


class Cli(unittest.TestCase):
    def test_autostart_on_off(self):
        calls = []
        with patch("core.settings.set_autostart", calls.append):
            for argv, want in ((["--autostart", "on"], True), (["--autostart", "off"], False), (["--autostart"], False)):
                with patch.object(sys, "argv", ["app.py"] + argv):
                    self.assertEqual(app.main(), 0)
        self.assertEqual(calls, [True, False, False])

    def test_uninstall_quiet_passed(self):
        got = {}
        with patch("core.uninstall.run", lambda quiet=False: got.setdefault("quiet", quiet) and 0), \
                patch.object(sys, "argv", ["app.py", "--uninstall", "--quiet"]):
            app.main()
        self.assertTrue(got["quiet"])

    def test_print_version(self):
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "print_version.py")], capture_output=True, text=True)
        self.assertRegex(out.stdout.strip(), r"^\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()


class Privacy(unittest.TestCase):
    def test_exe_build_only_gets_trimmed_captures(self):
        """exe 打包用的抓包文件只能留 devices.json 引用的那几帧（v0.66）。"""
        import csv
        import tempfile
        from tools.trim_captures import trimmed_copy
        with tempfile.TemporaryDirectory() as d:
            files = trimmed_copy(ROOT, Path(d) / "t")
            self.assertTrue(files)
            for f in files:
                with open(f, newline="", encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertLessEqual(len(rows), 10, f.name)       # 完整的抓包有几千行
            full = sum(1 for _ in (ROOT / "captures").rglob("*.extracted.csv"))
            self.assertLessEqual(len(files), full)

    def test_spec_uses_trimmed_copy(self):
        spec = (ROOT / "BatteryTray.spec").read_text(encoding="utf-8")
        self.assertIn("trimmed_copy(ROOT", spec)
        self.assertNotIn('(ROOT / "captures").rglob', spec)


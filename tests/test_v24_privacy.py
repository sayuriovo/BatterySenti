"""v24：发给别人的包里不能看出开发者自己有哪些设备。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import settings_app  # noqa: E402
from core import paths  # noqa: E402


class UnpluggedConfiguredDevicesHidden(unittest.TestCase):
    def data(self, enumerated):
        with patch.object(settings_app, "_enumerate", return_value=enumerated), \
             patch.object(settings_app, "read_state", return_value={}), \
             patch.object(settings_app, "_headsetcontrol_path", return_value=None):
            return settings_app.Api().get_data()

    def test_nothing_plugged_shows_nothing(self):
        self.assertEqual(self.data([])["devices"], [])

    def test_plugged_one_shows_only_that(self):
        info = dict(vendor_id=0x3057, product_id=0x2002, product_string="VAXEE", manufacturer_string="")
        names = [d["vidpid"] for d in self.data([info])["devices"]]
        self.assertEqual(names, ["3057:2002"])


class OldDataMovedOutOfProgramFolder(unittest.TestCase):
    def test_move(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            app, data = Path(a), Path(b)
            (app / "settings.json").write_text("{}", encoding="utf-8")
            (app / "logs").mkdir(); (app / "logs" / "state.json").write_text("{}", encoding="utf-8")
            (data / "logs").mkdir()                      # 新位置已经有 logs：旧的删掉
            with patch.object(paths, "APP_DIR", app), patch.object(paths, "DATA_ROOT", data):
                paths._move_old_data()
            self.assertFalse((app / "settings.json").exists()); self.assertTrue((data / "settings.json").exists())
            self.assertFalse((app / "logs").exists())


class CapturesTrimmed(unittest.TestCase):
    def test_trim_keeps_only_referenced_frames_and_selftest_still_passes(self):
        import shutil
        from core import config
        from tools import trim_captures
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as t:
            dst = Path(t) / "r"
            shutil.copytree(root / "protocol", dst / "protocol")
            shutil.copytree(root / "captures", dst / "captures")
            trim_captures.trim(dst)
            for csv_file in (dst / "captures").rglob("*.extracted.csv"):
                self.assertLessEqual(len(csv_file.read_text(encoding="utf-8").splitlines()), 7)
            import json
            raw = json.loads((dst / "protocol" / "devices.json").read_text(encoding="utf-8"))["devices"]
            devs = [config.check_device(d, base=dst) for d in raw]
            self.assertTrue(all(d["ready"] for d in devs), [d["problem"] for d in devs])


if __name__ == "__main__":
    unittest.main()

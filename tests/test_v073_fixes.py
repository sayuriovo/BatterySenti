"""v0.73：上线前检查修的两处——卡片等高线真的按 contour_choice 的风格画；BatteryHub.exe 打包前核对 SHA-256。"""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import desktop_widget  # noqa: E402
from tools import get_batteryhub  # noqa: E402


class CardUsesChosenStyle(unittest.TestCase):
    def test_style_passed_to_layer(self):
        """以前算出了 style 却没传给 _contour_layer，所以一直是默认的 A。"""
        item = ("mouse", "VAXEE NP-01S V3", 45, False, False, True)
        seen = set()
        for variant in range(12):
            _, style = desktop_widget.contour_choice(item[1], variant)
            with mock.patch.object(desktop_widget, "_contour_layer", return_value=None) as layer:
                desktop_widget._card(item, None, lambda v: v, 288, 62, 1.0, False, variant=variant)
            args, kwargs = layer.call_args
            used = kwargs.get("style", args[9] if len(args) > 9 else "A")
            self.assertEqual(used, style)
            seen.add(used)
        self.assertGreater(len(seen), 1)


class BatteryHubExeHash(unittest.TestCase):
    def test_repo_exe_matches_or_absent(self):
        exe = get_batteryhub.DEST / "BatteryHub.exe"
        if exe.is_file():
            self.assertTrue(get_batteryhub.exe_ok())

    def test_wrong_exe_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for n in get_batteryhub.WANTED:
                (d / n).write_bytes(b"x")
            (d / "VERSION.txt").write_text(get_batteryhub.ZIP_SHA256 + "\n", encoding="utf-8")
            with mock.patch.object(get_batteryhub, "DEST", d), mock.patch.object(get_batteryhub, "STAMP", d / "VERSION.txt"):
                self.assertFalse(get_batteryhub.exe_ok())
                self.assertFalse(get_batteryhub.already_ok())
                self.assertEqual(get_batteryhub.main(), 1)

    def test_hash_constant_shape(self):
        self.assertEqual(len(get_batteryhub.EXE_SHA256), 64)
        self.assertNotEqual(get_batteryhub.EXE_SHA256, hashlib.sha256(b"x").hexdigest())


if __name__ == "__main__":
    unittest.main()

"""v1.02 发布后的两处修正：面板底部分隔线不透明；英文界面里内置设备名不带中文。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import i18n  # noqa: E402
from core.i18n import name_en  # noqa: E402


class NameEnTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(name_en("ZOWIE DW 系列"), "ZOWIE DW")
        self.assertEqual(name_en("SteelSeries Aerox 5 Wireless 命运2版（有线）"), "SteelSeries Aerox 5 Wireless (wired)")
        self.assertEqual(name_en("Razer Basilisk V3 Pro 35K 幻影绿（无线）"), "Razer Basilisk V3 Pro 35K (wireless)")
        self.assertEqual(name_en("VXE 蜻蜓 R1 Pro（接收器）"), "VXE R1 Pro (receiver)")
        self.assertEqual(name_en("WLmouse 鼠标"), "WLmouse")
        self.assertEqual(name_en("ZOWIE 鼠标（有线）"), "ZOWIE mouse (wired)")
        self.assertEqual(name_en("Pulsar 鼠标（8K 接收器）"), "Pulsar mouse (8K receiver)")
        self.assertEqual(name_en("DualShock 4 无线接收器"), "DualShock 4 wireless receiver")
        self.assertEqual(name_en("Razer Atheris（接收器）"), "Razer Atheris (receiver)")

    def test_other_chinese_dropped(self):
        self.assertEqual(name_en("AJAZZ 黑爵"), "AJAZZ")           # 只留品牌和型号
        self.assertEqual(name_en("VAXEE XE-S"), "VAXEE XE-S")
        self.assertEqual(name_en("鼠标"), "mouse")

    def test_builtin_name_is_english_in_both_languages(self):
        import battery_tray
        dev = {"name": "ZOWIE DW 系列", "source": "family"}
        old = i18n._lang
        try:
            i18n._lang = "en"
            self.assertEqual(battery_tray.builtin_name(dev), "ZOWIE DW")
            self.assertEqual(battery_tray.builtin_name({"name": "我的 鼠标", "source": "manual"}), "我的 鼠标")
            i18n._lang = "zh"
            self.assertEqual(battery_tray.builtin_name(dev), "ZOWIE DW")
            self.assertEqual(battery_tray.builtin_name({"name": "VAXEE 鼠标", "name_en": "VAXEE mouse", "source": "protocol"}),
                             "VAXEE 鼠标")
        finally:
            i18n._lang = old


class PanelFooterLineTest(unittest.TestCase):
    def test_footer_line_is_opaque(self):
        from test_v102_tray_panel import monitor
        from core import tray_panel as tp
        rows = monitor(desktop_hidden=["c"]).panel_rows()
        lay = tp.Layout(rows, 1.0, tp.divider_index(rows))
        chrome = tp.render_chrome(lay, rows, 2)
        for x in range(lay.w // 4, lay.w * 3 // 4):
            self.assertEqual(chrome.getpixel((x, lay.footer_y))[3], 255)


if __name__ == "__main__":
    unittest.main()

"""v0.71：设备状态说明（\"休眠或未连接\"等）两种语言都存，切换语言时不用等设备重读就跟着变。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import i18n  # noqa: E402

CJK = re.compile(r"[一-鿿]")


class NoteFollowsLanguage(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("zh")

    def make(self):
        from battery_tray import Monitor
        m = Monitor.__new__(Monitor)
        m.devices = [{"id": "x", "name": "Mouse", "kind": "mouse"}]
        m.state = {"x": {"pct": None, "note": None, "time": None}}
        m.settings = {"names": {}}
        return m

    def test_note_read_in_chinese_shows_english_after_switch(self):
        i18n.set_language("zh")
        m = self.make()
        m._record(m.devices[0], None)              # 读的时候是中文
        self.assertIn("休眠", m.line(m.devices[0]))
        i18n.set_language("en")                    # 切到英文，设备没有重读
        self.assertFalse(CJK.search(m.line(m.devices[0])))
        self.assertIn("Asleep", m.line(m.devices[0]))

    def test_note_is_stored_in_both_languages(self):
        m = self.make()
        m._record(m.devices[0], None)
        note = m.state["x"]["note"]
        self.assertEqual(set(note), {"zh", "en"})

    def test_loc_passes_plain_strings_through(self):
        self.assertEqual(i18n.loc("定义格式错误"), "定义格式错误")
        self.assertIsNone(i18n.loc(None))

    def test_page_picks_language_from_note(self):
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertIn("const NOTE", html)
        self.assertIn("return NOTE(d.note)", html)




class BatteryIconColors(unittest.TestCase):
    """托盘图标（v0.73 起是切角电池，v0.72 时是电量环）：满电绿、平时黄、低电量红、没读到不填色。"""
    def color_near_bottom(self, pct):
        from core.icon import battery
        return battery(64, pct).getpixel((32, 54))[:3]     # 电池里面靠下的位置

    def test_full_is_green(self):
        r, g, b = self.color_near_bottom(100)
        self.assertGreater(g, r + 40)

    def test_not_full_is_yellow(self):
        r, g, b = self.color_near_bottom(85)
        self.assertGreater(r, 200)
        self.assertGreater(g, 150)
        self.assertLess(b, 100)

    def test_low_is_red(self):
        r, g, b = self.color_near_bottom(15)
        self.assertGreater(r, 180)
        self.assertLess(g, 120)

    def test_unknown_has_no_fill(self):
        r, g, b = self.color_near_bottom(None)
        self.assertLess(max(r, g, b) - min(r, g, b), 12)    # 只有灰色

    def test_level_fills_from_bottom(self):
        from core.icon import battery
        img = battery(64, 50)
        self.assertGreater(img.getpixel((32, 54))[0], 200)  # 下半部分是黄色
        top = img.getpixel((32, 22))[:3]
        self.assertLess(max(top) - min(top), 12)             # 上半部分还是灰色

    def test_all_tray_sizes(self):
        from core.icon import make_icon, TRAY_SIZES
        img = make_icon(42)
        self.assertEqual(img.size, (64, 64))
        self.assertEqual([i.size for i in img.encoderinfo["append_images"]], [(s, s) for s in TRAY_SIZES])


if __name__ == "__main__":
    unittest.main()

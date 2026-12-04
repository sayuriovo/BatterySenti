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




class TrayIconColors(unittest.TestCase):
    """托盘图标（v1.02 起是鼠标 + 电量环，透明底）：正常绿、低电量红、没读到只有淡淡的底环。
    环从 12 点钟方向顺时针走：右边那一点（3 点钟）在 25% 以上才有颜色，左边那一点（9 点钟）要 75% 以上。"""
    RIGHT, LEFT, MOUSE = (60, 32), (4, 32), (32, 32)   # v1.03 环贴满图标，环在离边 4 像素左右

    def px(self, pct, at, light=False, low=20):
        from core.icon import tray_icon
        return tray_icon(64, pct, low, light).getpixel(at)

    def test_normal_is_green(self):
        r, g, b, a = self.px(85, self.RIGHT)
        self.assertGreater(g, r + 40)
        self.assertGreater(a, 200)

    def test_low_is_red(self):
        r, g, b, a = self.px(15, (36, 4))                   # 15%：只走到 12 点钟右边一点
        self.assertGreater(r, 180)
        self.assertLess(g, 120)
        r, g, b, a = self.px(30, self.RIGHT, low=40)         # 红不红跟着提醒线走
        self.assertGreater(r, 180)

    def test_arc_follows_level(self):
        self.assertLess(self.px(50, self.LEFT)[3], 120)      # 50%：左边还只是淡淡的底环
        self.assertGreater(self.px(90, self.LEFT)[3], 200)   # 90%：左边也有颜色了

    def test_unknown_has_no_color(self):
        for at in (self.RIGHT, self.LEFT, self.MOUSE):
            r, g, b, a = self.px(None, at)
            self.assertLess(a, 120)                          # 只有淡淡的底环和鼠标

    def test_mouse_follows_taskbar(self):
        self.assertGreater(min(self.px(50, self.MOUSE)[:3]), 230)              # 深色任务栏：白鼠标
        self.assertLess(max(self.px(50, self.MOUSE, light=True)[:3]), 40)      # 浅色任务栏：墨色鼠标

    def test_all_tray_sizes(self):
        from core.icon import make_icon, TRAY_SIZES
        img = make_icon(42, light=False)
        self.assertEqual(img.size, (64, 64))
        self.assertEqual([i.size for i in img.encoderinfo["append_images"]], [(s, s) for s in TRAY_SIZES])
        self.assertEqual(make_icon(None).size, (64, 64))     # 不给 light 也能画（不是 Windows 时当深色）


if __name__ == "__main__":
    unittest.main()

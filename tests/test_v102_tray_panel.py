"""v1.02：托盘面板、固定到任务栏的设备图标、新设置项、设置窗口左侧导航。"""
import re
import unittest
from pathlib import Path

from battery_tray import Monitor
from core import tray_panel
from core.settings import DEFAULTS, clean

ROOT = Path(__file__).resolve().parents[1]


def monitor(desktop_hidden=(), hidden=(), taskbar_hidden=()):
    m = Monitor.__new__(Monitor)
    m.settings = {"names": {}, "desktop_widget": True, "desktop_hidden": list(desktop_hidden), "taskbar_widget": True,
                  "taskbar_hidden": list(taskbar_hidden), "hidden_devices": list(hidden), "tray_icon_style": "ring"}
    m.hidden = set(hidden)
    m.low = 20
    m.devices = [{"id": i, "name": i.upper(), "kind": "mouse"} for i in ("a", "b", "c", "d")]
    m.state = {d["id"]: {"present": True, "pct": 50, "charging": None, "stale": False} for d in m.devices}
    m.state["d"]["present"] = False
    return m


class PanelRows(unittest.TestCase):
    def test_desktop_devices_first_then_others(self):
        rows = monitor(desktop_hidden=["a"], taskbar_hidden=["b", "a"]).panel_rows()
        self.assertEqual([r["id"] for r in rows], ["b", "c", "a"])          # d 没插着，不显示
        self.assertEqual([r["on_desktop"] for r in rows], [True, True, False])
        self.assertEqual([r["pinned"] for r in rows], [False, True, False])   # "pinned" = 在任务栏电量条上
        self.assertEqual(tray_panel.divider_index(rows), 2)

    def test_hidden_device_is_not_in_panel(self):
        rows = monitor(hidden=["b"]).panel_rows()
        self.assertNotIn("b", [r["id"] for r in rows])

    def test_taskbar_bar_follows_taskbar_hidden_and_style(self):
        items = monitor(taskbar_hidden=["b"]).widget_items()
        self.assertEqual(len(items), 2)                                      # a、c；b 拿出去了，d 没插着
        self.assertTrue(all(i[5] == "ring" for i in items))

    def test_click_toggles_taskbar(self):
        m = monitor()
        m.ensure_widget = lambda: None
        m.widget = m.panel = None
        import battery_tray
        saved = {}
        orig = (battery_tray.load_settings, battery_tray.settings_mtime)
        import core.settings as cs
        orig_save = cs.save_settings
        try:
            battery_tray.load_settings = lambda: dict(DEFAULTS)
            battery_tray.settings_mtime = lambda: 0
            cs.save_settings = lambda d: saved.update(d) or clean(d)
            m.panel_action("pin", "b")
            self.assertEqual(m.settings["taskbar_hidden"], ["b"])
            self.assertEqual(m.settings["desktop_hidden"], ["b"])           # v1.03：桌面卡片一起拿掉
            self.assertFalse(m.on_desktop(next(d for d in m.devices if d["id"] == "b")))
            m.panel_action("pin", "b")
            self.assertEqual(m.settings["taskbar_hidden"], [])
            self.assertEqual(m.settings["desktop_hidden"], [])               # 放回去时桌面卡片也回来
            m.settings["taskbar_widget"] = False                             # 电量条关着：点了就打开，只放这一台
            m.panel_action("pin", "c")
            self.assertTrue(saved["taskbar_widget"])
            self.assertEqual(m.settings["taskbar_hidden"], ["a", "b", "d"])
        finally:
            battery_tray.load_settings, battery_tray.settings_mtime = orig
            cs.save_settings = orig_save

    def test_desktop_cards_off_means_nothing_flies(self):
        m = monitor()
        m.settings["desktop_widget"] = False
        rows = m.panel_rows()
        self.assertFalse(any(r["on_desktop"] for r in rows))
        self.assertIsNone(tray_panel.divider_index(rows))


class PanelLayout(unittest.TestCase):
    def rows(self):
        return monitor(desktop_hidden=["c"]).panel_rows()

    def test_hit_cards_and_buttons(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.5, tray_panel.divider_index(rows))
        for (x, y, w, h), row in zip(lay.cards, rows):
            self.assertEqual(lay.hit(x + w / 2, y + h / 2, rows), ("card", row["id"]))
        bx, by, bw, bh = lay.refresh_btn
        self.assertEqual(lay.hit(bx + 1, by + 1, rows), ("refresh",))
        bx, by, bw, bh = lay.settings_btn
        self.assertEqual(lay.hit(bx + bw - 1, by + bh - 1, rows), ("settings",))
        self.assertIsNone(lay.hit(0, lay.h - 1, rows))

    def test_divider_pushes_later_rows_down(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0, tray_panel.divider_index(rows))
        self.assertIsNotNone(lay.divider_y)
        self.assertGreater(lay.cards[2][1] - lay.cards[1][1], lay.cards[1][1] - lay.cards[0][1])
        self.assertGreater(lay.h, lay.footer_y)

    def test_open_animation_ends_in_place(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0, tray_panel.divider_index(rows))
        desk = [(-100, 500, 100, 20), (-100, 530, 100, 20)]
        mo = tray_panel.Motion(lay, rows, desk, opening=True)
        chrome, states, done = mo.at(0)
        self.assertFalse(done)
        self.assertAlmostEqual(states[0][0], -100, places=3)               # 从桌面卡片的位置出发
        self.assertAlmostEqual(states[0][1], 500, places=3)
        chrome, states, done = mo.at(mo.duration + .01)
        self.assertTrue(done)
        self.assertEqual(chrome, (1.0, 0.0))
        for (x, y, w, h), st in zip(lay.cards, states):
            self.assertAlmostEqual(st[0], x, places=3)
            self.assertAlmostEqual(st[1], y, places=3)
            self.assertEqual(st[4], 1.0)

    def test_close_animation_returns_to_desktop(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0, tray_panel.divider_index(rows))
        desk = [(-100, 500, 100, 20), (-100, 530, 100, 20)]
        mo = tray_panel.Motion(lay, rows, desk, opening=False)
        _, states, done = mo.at(mo.duration + .01)
        self.assertTrue(done)
        self.assertAlmostEqual(states[0][0], -100, places=3)
        self.assertEqual(states[2][4], 0)                                   # 不在桌面上的那行已经淡出

    def test_without_desktop_only_fades(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0)
        mo = tray_panel.Motion(lay, rows, None, opening=True)
        self.assertAlmostEqual(mo.duration, tray_panel.SHARPEN)
        self.assertEqual(mo.fly_progress(0), 1.0)

    def test_mech_curve_endpoints(self):
        self.assertAlmostEqual(tray_panel.mech(0), 0, places=4)
        self.assertAlmostEqual(tray_panel.mech(1), 1, places=4)
        self.assertGreater(tray_panel.mech(.3), .3)                         # 先快后慢

    def test_compose_size(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0)
        from PIL import Image
        chrome = Image.new("RGBA", (lay.w, lay.h), (255, 255, 255, 255))
        cards = [Image.new("RGBA", (w, h), (0, 0, 0, 255)) for _, _, w, h in lay.cards]
        frame = tray_panel.compose(lay, chrome, cards, (1, 0), [c + (1, 0) for c in lay.cards])
        self.assertEqual(frame.size, (lay.w, lay.h))
        x, y, w, h = lay.cards[0]
        self.assertEqual(frame.getpixel((x + 2, y + 2))[:3], (0, 0, 0))

    def test_taskbar_cards_are_light(self):
        """在电量条上的卡片用浅色（白底），和浅色桌面卡片飞进来时一样；不在的用深色。"""
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0)
        on = tray_panel.render_card(lay, dict(rows[0], pinned=True))
        off = tray_panel.render_card(lay, dict(rows[0], pinned=False))
        at = (lay.card_w // 2, lay.card_h - 6)
        self.assertGreater(sum(on.getpixel(at)[:3]), 600)
        self.assertLess(sum(off.getpixel(at)[:3]), 200)
        self.assertEqual(on.getpixel((lay.card_w - 2, 1))[:3], tray_panel.ACCENT)      # 黄色小角
        self.assertNotEqual(off.getpixel((lay.card_w - 2, 1))[:3], tray_panel.ACCENT)

    def test_fader_blends_and_fades(self):
        rows = self.rows()
        lay = tray_panel.Layout(rows, 1.0)
        chrome = tray_panel.render_chrome(lay, rows, 1)
        f = tray_panel.Fader(chrome, 8)
        self.assertIs(f.at(1.0, 0.0), chrome)
        half = f.at(0.5, 4)
        self.assertEqual(half.size, chrome.size)
        x, y = lay.w // 2, lay.h // 2
        self.assertAlmostEqual(half.getpixel((x, y))[3], chrome.getpixel((x, y))[3] * .5, delta=2)
        frame = tray_panel.compose(lay, f, [], (1.0, 0.0), [])
        self.assertIsNot(frame, chrome)                                     # 拼帧不能改到缓存的底板
        self.assertEqual(frame.tobytes(), chrome.tobytes())

    def test_wipe_phases(self):
        self.assertIsNone(tray_panel.wipe_at(0))
        self.assertEqual(tray_panel.wipe_at(.35), (0.0, 1.0))
        self.assertIsNone(tray_panel.wipe_at(.9))


class BatteryBar(unittest.TestCase):
    def test_every_style_draws(self):
        from core.taskbar_widget import BAR_STYLES, render_strip
        old = render_strip([("mouse", 80, False, False)], 40)
        for style in BAR_STYLES:
            for kind in ("mouse", "keyboard", "headset", "gamepad", "device", "unknown"):
                img = render_strip([(kind, 80, False, False, True, style), (kind, "高", True, False, None, style),
                                    (kind, None, False, False, None, style)], 40, 1.25, style == "ring")
                self.assertEqual(img.height, 40)
                self.assertGreater(img.getchannel("A").getextrema()[1], 0)
        self.assertGreater(render_strip([("mouse", 80, False, False, None, "pill")], 40).width, old.width)
        self.assertEqual(render_strip([("mouse", 80, False, False, None, "plain")], 40).tobytes(), old.tobytes())   # 默认 = v1.01 原样

    def test_pill_fill_follows_level(self):
        from core.taskbar_widget import render_strip
        def green_cols(pct):
            img = render_strip([("mouse", pct, False, False, None, "pill")], 48)
            return sum(1 for x in range(img.width) if img.getpixel((x, 12))[1] > 150 and img.getpixel((x, 12))[0] < 150)
        self.assertGreater(green_cols(90), green_cols(30))

    def test_low_is_red(self):
        from core.taskbar_widget import render_strip
        for style in ("plain", "pill", "ring", "dial"):
            img = render_strip([("mouse", 50, False, True, None, style)], 48)
            reds = [img.getpixel((x, y)) for x in range(img.width) for y in range(img.height)]
            self.assertTrue([p for p in reds if p[3] > 200 and p[0] > 200 and p[1] < 60], style)


class PanelCursor(unittest.TestCase):
    def test_window_class_has_cursor(self):
        """窗口类没给光标时，鼠标在面板上一直是“箭头 + 转圈”（用户 12-03 报的）。Windows 才跑得了，这里只查代码。"""
        src = (ROOT / "core" / "taskbar_widget.py").read_text(encoding="utf-8")
        self.assertIn("wc.hCursor = user32.LoadCursorW(None, IDC_ARROW)", src)
        self.assertIn("WM_SETCURSOR", (ROOT / "core" / "tray_panel.py").read_text(encoding="utf-8"))


class NewSettings(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(DEFAULTS["tray_icon_style"], "plain")
        self.assertTrue(DEFAULTS["panel_animation"])
        self.assertEqual(DEFAULTS["desktop_hidden"], [])
        self.assertEqual(DEFAULTS["taskbar_hidden"], [])
        self.assertNotIn("pinned_devices", DEFAULTS)

    def test_bad_icon_style_falls_back(self):
        self.assertEqual(clean({"tray_icon_style": "line"})["tray_icon_style"], "plain")
        self.assertEqual(clean({"tray_icon_style": "dial"})["tray_icon_style"], "dial")

    def test_lists_are_cleaned(self):
        s = clean({"desktop_hidden": ["b", "a"], "taskbar_hidden": ["x"]})
        self.assertEqual(s["desktop_hidden"], ["a", "b"])
        self.assertEqual(s["taskbar_hidden"], ["x"])


class SettingsPage(unittest.TestCase):
    html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")

    def test_nav_pages(self):
        pages = re.findall(r'class="nav-item" data-page="(\w+)"', self.html)
        self.assertEqual(pages, ["devices", "reading", "display", "general", "feedback", "library"])
        for p in pages:
            self.assertIn(f'<section class="page" data-page="{p}"', self.html)

    def test_ids_still_unique(self):
        body = self.html[self.html.index("<body>"):self.html.index("<script>")]    # 脚本里的模板字符串不算
        ids = re.findall(r'\sid="([\w-]+)"', body)
        dup = {i for i in ids if ids.count(i) > 1}
        self.assertFalse(dup, dup)

    def test_single_language_button_next_to_version(self):
        self.assertRegex(self.html, r'<div class="nav-foot"><span id="version"></span><button id="langBtn"')
        self.assertEqual(self.html.count('id="langBtn"'), 1)

    def test_new_switches_present(self):
        for needle in ('id="panelAnim"', 'id="iconStyles"', "placeChip(", "taskbar_hidden", "desktop_hidden", "panel_animation", "tray_icon_style", "desktop_hidden"):
            self.assertIn(needle, self.html)

    def test_window_size(self):
        text = (ROOT / "settings_app.py").read_text(encoding="utf-8")
        self.assertIn("width=980, height=700", text)


if __name__ == "__main__":
    unittest.main()

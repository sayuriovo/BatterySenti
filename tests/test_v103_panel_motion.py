"""v1.03：面板开着时行顺序不变、飞的卡片样子交叉过渡、托盘图标变大。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import tray_panel as tp
from test_v102_tray_panel import monitor


class FrozenOrder(unittest.TestCase):
    def test_keeps_order_and_groups(self):
        old = [{"id": "a", "on_desktop": True, "pinned": True, "item": 1},
               {"id": "b", "on_desktop": False, "pinned": False, "item": 2}]
        new = [{"id": "b", "on_desktop": False, "pinned": True, "item": 3},
               {"id": "a", "on_desktop": False, "pinned": False, "item": 4}]
        rows = tp.frozen_order(old, new)
        self.assertEqual([r["id"] for r in rows], ["a", "b"])
        self.assertEqual([r["on_desktop"] for r in rows], [True, False])   # 分组不变，不会关掉重开
        self.assertEqual([r["item"] for r in rows], [4, 3])                # 内容是新的
        self.assertFalse(rows[0]["pinned"])

    def test_device_added_reopens(self):
        old = [{"id": "a", "on_desktop": True}]
        self.assertIsNone(tp.frozen_order(old, old + [{"id": "b", "on_desktop": False}]))
        self.assertIsNone(tp.frozen_order(old, []))


class StyleMix(unittest.TestCase):
    def test_smooth_crossfade(self):
        self.assertEqual(tp.style_mix(0), 0)
        self.assertEqual(tp.style_mix(.3), 0)
        self.assertAlmostEqual(tp.style_mix(.5), .5)
        self.assertEqual(tp.style_mix(.7), 1)
        self.assertEqual(tp.style_mix(1), 1)
        vals = [tp.style_mix(i / 100) for i in range(101)]
        self.assertEqual(vals, sorted(vals))


class ChromeKey(unittest.TestCase):
    def test_same_look_same_key(self):
        rows = monitor().panel_rows()
        a = tp.Layout(rows, 1.0, tp.divider_index(rows))
        b = tp.Layout(rows, 1.0, tp.divider_index(rows))
        self.assertEqual(tp.chrome_key(a, rows, 2), tp.chrome_key(b, rows, 2))   # 重新打开也能用缓存
        self.assertNotEqual(tp.chrome_key(a, rows, 2), tp.chrome_key(a, rows, 1))

    def test_fader_warm(self):
        img = tp.render_chrome(tp.Layout([], 1.0), [], 0)
        f = tp.Fader(img, 8).warm()
        self.assertIsNotNone(f._blurred)


class TrayIconSize(unittest.TestCase):
    def test_ring_reaches_edge(self):
        from core.icon import tray_icon
        im = tray_icon(32, 100)
        self.assertGreater(im.getpixel((1, 16))[3], 200)      # 环贴到图标边上（以前离边 3–4 像素）


if __name__ == "__main__":
    unittest.main()

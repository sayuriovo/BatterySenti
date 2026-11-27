"""v0.43 / v0.44：桌面卡片充电时的过渡动画和等高线（v0.44 卡片本身换回 v0.32 的样子）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import contours  # noqa: E402
from core.desktop_widget import ANIM_OFF, ANIM_ON, ChargeAnimator, render_cards  # noqa: E402

ITEMS = [("headset", "Razer BlackShark V3 Pro", 99, False, False, None),
         ("mouse", "VAXEE NP-01S V3", 45, False, False, True)]


class Contours(unittest.TestCase):
    def test_lines_inside_and_heavy_every_fifth(self):
        thin, heavy = contours.segments(288, 62, 1017)
        self.assertTrue(thin and heavy)
        for x0, y0, x1, y1 in thin + heavy:
            self.assertTrue(-1 <= x0 <= 290 and -1 <= y0 <= 64 and -1 <= x1 <= 290 and -1 <= y1 <= 64)

    def test_same_seed_same_lines(self):
        self.assertEqual(contours.segments(100, 40, 5), contours.segments(100, 40, 5))
        self.assertNotEqual(contours.segments(100, 40, 5), contours.segments(100, 40, 6))


class Flow(unittest.TestCase):
    """v0.47：充电时等高线像地图一样慢慢平移（一条首尾相接的等高线带）。"""

    def strip(self):
        from core.desktop_widget import _strip_alpha
        return _strip_alpha(264, 48, 77, 1.0, wait=True)

    def test_strip_wraps_without_seam(self):
        strip = self.strip()
        self.assertEqual(strip.size, (264 * 4, 48))
        # 首尾相接处（最后一列 → 第一列）相邻两列的差别，应该和带子其他地方相邻两列的差别差不多
        cols = [strip.crop((x, 0, x + 1, 48)).tobytes() for x in range(strip.width)]
        diff = lambda a, b: sum(abs(p - q) for p, q in zip(a, b)) / len(a)
        typical = sum(diff(cols[x], cols[x + 1]) for x in range(strip.width - 1)) / (strip.width - 1)
        self.assertLess(diff(cols[-1], cols[0]), typical * 1.1)       # 实测：接缝 37，正常 62，不相关的两列 78

    def test_pan_loops_and_moves(self):
        from core.desktop_widget import _contour_layer
        self.strip()
        args = (264, 48, 77, (25, 25, 25), 135, 1.0)
        a = _contour_layer(*args, pan=0.0, wait=True)
        self.assertEqual(a.tobytes(), _contour_layer(*args, pan=264 * 4, wait=True).tobytes())   # 走完一圈回到原样
        self.assertNotEqual(a.tobytes(), _contour_layer(*args, pan=30.0, wait=True).tobytes())
        self.assertNotEqual(a.tobytes(), _contour_layer(*args, pan=0.5, wait=True).tobytes())    # 半个像素也会动（连续）
        across = _contour_layer(*args, pan=264 * 4 - 100, wait=True)          # 跨过带子尾巴也能拼出来
        self.assertEqual(across.size, (264, 48))

    def test_not_charging_ignores_flow(self):
        plain = [ITEMS[0]]
        self.assertEqual(render_cards(plain, 1.0, False, flow=0.0).tobytes(),
                         render_cards(plain, 1.0, False, flow=9.0).tobytes())

    def test_lines_antialiased(self):
        hist = self.strip().histogram()
        self.assertGreater(sum(1 for n in hist if n), 20)      # 用到的不同透明度超过 20 种：边缘是平滑的

    def test_pending_until_ready(self):
        from core import desktop_widget as dw
        item = [("mouse", "brand new name", 50, False, False, True)]
        img = render_cards(item, 1.0, False)                  # 第一次：后台还在算
        self.assertTrue(img.info["pending"])
        self.assertFalse(render_cards(item, 1.0, False, wait=True).info["pending"])


class RandomStyle(unittest.TestCase):
    """v0.52：每次开始充电，在 A、B、E、D 里随机挑一种风格、一片新地形。"""

    def test_only_pool_styles_and_all_used(self):
        from core.desktop_widget import contour_choice
        styles = {contour_choice("VAXEE NP-01S V3", v)[1] for v in range(400)}
        self.assertEqual(styles, set("ABED"))

    def test_same_variant_same_choice(self):
        from core.desktop_widget import contour_choice
        self.assertEqual(contour_choice("Mouse", 12345), contour_choice("Mouse", 12345))

    def test_new_variant_each_charge(self):
        a = ChargeAnimator()
        off = [ITEMS[0]]
        on = [ITEMS[0][:5] + (True,)]
        a.frame(off, now=0)
        seen = set()
        for k in range(20):
            a.frame(on, now=10 + k * 10)
            seen.add(a.variants(on)[0])
            a.frame(off, now=15 + k * 10)
            self.assertEqual(a.variants(off)[0], a.variants(on)[0])   # 拔线以后（淡出时）不换
        self.assertGreater(len(seen), 15)


class Animator(unittest.TestCase):
    def test_first_sight_no_animation_then_transition(self):
        a = ChargeAnimator()
        self.assertEqual(a.frame(ITEMS, now=0), [None, None])          # 启动时已经在充电：直接显示，不播
        plugged = [ITEMS[0][:5] + (True,), ITEMS[1]]
        self.assertEqual(a.frame(plugged, now=10)[0], ("on", 0.0))      # 开始充电
        self.assertAlmostEqual(a.frame(plugged, now=10 + ANIM_ON / 2)[0][1], 0.5)
        self.assertIsNone(a.frame(plugged, now=10 + ANIM_ON + .01)[0])  # 播完
        self.assertEqual(a.frame(ITEMS, now=20)[0], ("off", 0.0))        # 拔掉充电线
        self.assertIsNone(a.frame(ITEMS, now=20 + ANIM_OFF + .01)[0])

    def test_reduced_motion(self):
        a = ChargeAnimator()
        a.frame(ITEMS, now=0, enabled=False)
        plugged = [ITEMS[0][:5] + (True,), ITEMS[1]]
        self.assertEqual(a.frame(plugged, now=1, enabled=False), [None, None])

    def test_stale_card_counts_as_not_charging(self):
        a = ChargeAnimator()
        a.frame(ITEMS, now=0)
        stale = [ITEMS[0], ITEMS[1][:3] + (True,) + ITEMS[1][4:]]
        self.assertEqual(a.frame(stale, now=1)[1], ("off", 0.0))


class Render(unittest.TestCase):
    def test_frames_render_and_differ(self):
        still = render_cards(ITEMS, 1.0, True)
        wipe = render_cards(ITEMS, 1.0, True, anim=[("on", .2), None], wait=True)
        mid = render_cards(ITEMS, 1.0, True, anim=[("on", .7), None], wait=True)
        self.assertEqual(still.size, wipe.size)
        self.assertNotEqual(wipe.tobytes(), mid.tobytes())
        # 擦过去的那一刻，第一张卡片左半边是黄色
        px = wipe.getpixel((20, 24))
        self.assertEqual(px[:3], (254, 236, 0))

    def test_contours_only_while_charging(self):
        plain = render_cards([ITEMS[0]], 1.0, False)
        charging = render_cards([ITEMS[0][:5] + (True,)], 1.0, False, wait=True)
        # 卡片右半边（数字左边一点）有没有等高线：充电时多出来的墨色像素
        box = (110, 1, 170, 11)        # 名字上方的空白条，避开闪电和文字
        self.assertNotEqual(plain.crop(box).tobytes(), charging.crop(box).tobytes())


if __name__ == "__main__":
    unittest.main()

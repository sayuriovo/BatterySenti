"""v1.05：设置窗口按钮文字上下居中（issue #1）。真正的居中靠浏览器里量像素，这里只防止行高和高度被改回去。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ButtonCenter(unittest.TestCase):
    def setUp(self):
        self.css = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8").split("</style>", 1)[0]

    def rule(self, selector):
        m = re.search(r"^  " + re.escape(selector) + r" \{([^}]*)\}", self.css, re.M)
        self.assertIsNotNone(m, selector)
        return m.group(1)

    def test_whole_pixel_line_height(self):
        self.assertIn("line-height: 18px", self.rule("button"))

    def test_12px_buttons_have_odd_height(self):
        for sel in ("button", "button.primary", ".tab"):
            height = int(re.search(r"min-height: (\d+)px", self.rule(sel)).group(1))
            self.assertEqual(height % 2, 1, sel)

    def test_11px_buttons_have_top_padding(self):
        for sel in ("#langBtn", ".mini", ".place"):
            self.assertRegex(self.rule(sel), r"padding: 1px \d+px 0", sel)

    def test_version(self):
        text = (ROOT / "battery_tray.py").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'VERSION = "([^"]+)"', text).group(1), "v1.05")
        log = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## v1.05 (", log)
        self.assertIn("## v1.05（", log)


if __name__ == "__main__":
    unittest.main()

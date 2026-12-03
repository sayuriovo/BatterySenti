"""v1.02：设置里“设备读不到电量？可以自己适配”引导。"""
import unittest
from pathlib import Path
from unittest import mock

from core.settings import clean

ROOT = Path(__file__).resolve().parents[1]


class AdaptGuideTest(unittest.TestCase):
    def test_progress_kept_in_settings(self):
        out = clean({"adapt_guide": {"open": True, "tab": "ai", "step": 3, "done": [0, 1, 1, 9, "x"],
                                     "aiPath": "D:\\x", "aiDev": "3057:0002", "evil": "<script>"}})
        self.assertEqual(out["adapt_guide"], {"open": True, "tab": "ai", "step": 3, "done": [0, 1],
                                              "aiPath": "D:\\x", "aiDev": "3057:0002"})

    def test_bad_values_dropped(self):
        self.assertEqual(clean({"adapt_guide": "x"})["adapt_guide"], {})
        self.assertEqual(clean({"adapt_guide": {"tab": "web", "step": 7, "open": "yes"}})["adapt_guide"], {})

    def test_wireshark_site_is_fixed(self):
        import settings_app
        with mock.patch("webbrowser.open") as op:
            self.assertTrue(settings_app.Api().open_wireshark_site())
        op.assert_called_once_with("https://www.wireshark.org/download.html")

    def test_page_has_guide(self):
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="adaptGuide"', html)
        self.assertIn("open_wireshark_site", html)
        self.assertNotIn('localStorage.setItem("adaptGuide"', html)


if __name__ == "__main__":
    unittest.main()

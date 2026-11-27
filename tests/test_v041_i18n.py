"""v0.41：中文 / English 界面。"""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import i18n  # noqa: E402
from core.settings import clean  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CJK = re.compile(r"[一-鿿]")


class Language(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("zh")

    def test_setting_values(self):
        self.assertEqual(clean({"language": "en"})["language"], "en")
        self.assertEqual(clean({"language": "klingon"})["language"], "auto")
        self.assertEqual(clean({})["language"], "auto")

    def test_tr_and_levels(self):
        i18n.set_language("en")
        self.assertEqual(i18n.tr("低", "Low"), "Low")
        self.assertEqual(i18n.level_text("Medium"), "Medium")
        i18n.set_language("zh")
        self.assertEqual(i18n.level_text("Medium"), "中")

    def test_learn_messages_in_english(self):
        from core import capture_learn
        from tests.fake_capture import feature_device
        i18n.set_language("en")
        with tempfile.TemporaryDirectory() as d:
            a = feature_device(63).save(Path(d) / "a.pcapng")
            r = capture_learn.analyze([(a, 63)], "3554", "F517")
            self.assertFalse(CJK.search(r["message"] + "".join(r["warnings"])), r)
            self.assertFalse(CJK.search(capture_learn.analyze([(a, 63)], "373B", "12AE")["message"]))

    def test_every_static_text_has_english(self):
        """页面里写死的中文，必须在某个带 data-en 的元素里（切换时整块换掉）。"""
        from html.parser import HTMLParser
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        body = html.split("<body>")[1].split("<script>")[0]
        missing = []
        VOID = {"input", "br", "img", "meta", "link", "hr"}

        class P(HTMLParser):
            stack = []

            def handle_starttag(self, tag, attrs):
                if tag in VOID:
                    return
                a = dict(attrs)
                self.stack.append("data-en" in a or a.get("class") == "more-btn" or a.get("id") == "trayText")

            def handle_endtag(self, tag):
                if tag not in VOID and self.stack:
                    self.stack.pop()

            def handle_data(self, text):
                if CJK.search(text) and not any(self.stack):
                    missing.append(text.strip())
        P().feed(body)
        self.assertEqual(missing, [], missing)

    def test_tray_notes_follow_language(self):
        from battery_tray import Monitor
        i18n.set_language("en")
        m = Monitor.__new__(Monitor)
        m.devices = [{"id": "x", "name": "Mouse", "kind": "mouse"}]
        m.state = {"x": {"pct": None, "note": None, "time": None}}
        m.settings = {"names": {}}
        m._record(m.devices[0], None)
        self.assertFalse(CJK.search(i18n.loc(m.state["x"]["note"])))
        self.assertFalse(CJK.search(m.line(m.devices[0])))


class V042Fixes(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("zh")

    def test_devices_json_english_names(self):
        import json
        devs = json.loads((ROOT / "protocol" / "devices.json").read_text(encoding="utf-8"))["devices"]
        for d in devs:
            if CJK.search(d["name"]):
                self.assertTrue(d.get("name_en") and not CJK.search(d["name_en"]), d["id"])

    def test_tray_name_follows_language(self):
        from battery_tray import Monitor
        m = Monitor.__new__(Monitor)
        m.settings = {"names": {}}
        dev = {"id": "vaxee", "name": "VAXEE NP-01S V3 鼠标", "name_en": "VAXEE NP-01S V3 mouse"}
        i18n.set_language("en")
        self.assertEqual(m.name(dev), "VAXEE NP-01S V3 mouse")
        i18n.set_language("zh")
        self.assertEqual(m.name(dev), "VAXEE NP-01S V3 鼠标")
        m.settings = {"names": {"vaxee": "我的鼠标"}}
        i18n.set_language("en")
        self.assertEqual(m.name(dev), "我的鼠标")       # 用户自己起的名字不翻译

    def test_engine_status_english(self):
        from core import batteryhub
        i18n.set_language("en")
        self.assertFalse(CJK.search(batteryhub.information()["status"]))


if __name__ == "__main__":
    unittest.main()

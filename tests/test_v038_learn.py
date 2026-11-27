"""v0.38：从用户自己的抓包学会读电量（core/capture_parse.py、core/capture_learn.py）。抓包都是测试里生成的假文件。"""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import capture_learn as cl  # noqa: E402
from core.capture_parse import CaptureError, parse_bytes  # noqa: E402
from tests.fake_capture import Capture, feature_device, output_device  # noqa: E402

COLS = [{"usage_page": "FF00", "usage": "0001"}]


class Base(unittest.TestCase):
    def setUp(self):
        from core.i18n import set_language
        set_language("zh")
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        learned = self.dir / "learned"
        self.patches = [patch.object(cl, "LEARNED_DIR", learned),
                        patch.object(cl, "LEARNED_FILE", learned / "devices.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def cap(self, name, capture):
        return capture.save(self.dir / name)


class Parse(Base):
    def test_rows_and_descriptor(self):
        rows, desc = parse_bytes(feature_device(63).pcapng())
        self.assertEqual(desc, {"1.5": {"3554:F517"}})
        sets = [r for r in rows if r["request"] == "SET_REPORT"]
        self.assertEqual((sets[0]["dir"], sets[0]["report_type"], sets[0]["report_id"], sets[0]["interface"]),
                         ("OUT", "Feature", 14, 1))
        gets = [r for r in rows if r["request"] == "GET_REPORT"]
        self.assertEqual(bytes.fromhex(gets[0]["hex"])[5], 63)
        self.assertTrue(any(r["device"] == "1.9" for r in rows))     # 键盘也在抓包里

    def test_not_a_capture(self):
        with self.assertRaises(CaptureError):
            parse_bytes(b"hello world, this is not a capture file at all")

    def test_capture_without_usb(self):
        c = Capture()
        data = c.pcapng().replace(b"\xf9\x00", b"\x01\x00", 1)    # 链路类型改成以太网
        with self.assertRaises(CaptureError):
            parse_bytes(data)


class Analyze(Base):
    def test_one_capture_previews_but_cannot_save(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 63)], "3554", "f517")
        self.assertTrue(r["ok"])
        self.assertFalse(r["savable"])
        self.assertIn("很可能", r["message"])
        with self.assertRaises(cl.ConfigError):
            cl.save(r, "M", "mouse", COLS)

    def test_two_captures_percent(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 63),
                        (self.cap("b.pcapng", feature_device(41)), 41)], "3554", "F517")
        self.assertTrue(r["savable"])
        _, _, _, req_hex, resp_kind, off, scale = r["best"]["key"]
        self.assertEqual((req_hex[:10], resp_kind, off, scale), ("0ea50b0101", "feature", 5, "percent"))

    def test_levels_0_to_20(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(60, level_scale=20)), 60),
                        (self.cap("b.pcapng", feature_device(35, level_scale=20)), 35)], "3554", "F517")
        self.assertTrue(r["savable"])
        self.assertEqual(r["best"]["key"][6], "max:20")

    def test_output_input_device(self):
        r = cl.analyze([(self.cap("a.pcapng", output_device(19)), 19),
                        (self.cap("b.pcapng", output_device(55)), 55)], "1532", "0577")
        dev, _ = cl.build_definition(r, "BS", "headset", COLS)
        br = dev["battery_read"]
        self.assertEqual((br["request"]["method"], br["request"]["report_id"]), ("output", 2))
        self.assertEqual((br["response"]["method"], br["response"]["battery_offset"]), ("input", 13))

    def test_settings_write_with_constant_byte_not_learned(self):
        # 只有一条"写设置"命令，回复里有个固定值 63。第一个抓包电量正好 63，第二个 41：不能当成电量
        def dev():
            c = Capture()
            c.descriptor(0x3554, 0xF517)
            for _ in range(2):
                c.set_feature(0x0e, bytes.fromhex("0ea5310101") + bytes([0x3f, 2]) + bytes(57))
                c.get_feature(0x0e, bytes.fromhex("0ea5310101") + bytes([0, 2, 63]) + bytes(56))
            return c
        r = cl.analyze([(self.cap("a.pcapng", dev()), 63), (self.cap("b.pcapng", dev()), 41)], "3554", "F517")
        self.assertFalse(r["ok"])

    def test_wrong_number_not_found(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 50)], "3554", "F517")
        self.assertFalse(r["ok"])

    def test_deny_list(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 63)], "373B", "12AE")
        self.assertFalse(r["ok"])
        self.assertIn("禁止列表", r["message"])

    def test_bad_input(self):
        self.assertFalse(cl.analyze([], "3554", "F517")["ok"])
        self.assertFalse(cl.analyze([(self.dir / "nope.pcapng", 50)], "3554", "F517")["ok"])
        self.assertFalse(cl.analyze([(self.cap("a.pcapng", feature_device(63)), 0)], "3554", "F517")["ok"])

    def test_missing_descriptor_warns(self):
        c = feature_device(63)
        c.packets = c.packets[2:]       # 去掉设备描述符
        c2 = feature_device(41)
        c2.packets = c2.packets[2:]
        r = cl.analyze([(self.cap("a.pcapng", c), 63), (self.cap("b.pcapng", c2), 41)], "3554", "F517")
        self.assertTrue(r["savable"])
        self.assertTrue(any("描述符" in w for w in r["warnings"]))


class SaveLoad(Base):
    def learned(self):
        r = cl.analyze([(self.cap("my capture.pcapng", feature_device(63)), 63),
                        (self.cap("b.pcapng", feature_device(41)), 41)], "3554", "F517")
        return cl.save(r, "Scyrox V8", "mouse", COLS)

    def test_save_check_and_load(self):
        dev = self.learned()
        self.assertTrue(dev["ready"], dev["problem"])
        loaded = cl.load_all()
        self.assertEqual([d["id"] for d in loaded], ["learned:learned_3554_f517"])
        self.assertTrue(loaded[0]["ready"])
        self.assertEqual(loaded[0]["origin"], "learned")

    def test_evidence_only_used_frames_no_keyboard(self):
        self.learned()
        files = list((cl.LEARNED_DIR / "captures" / "learned_3554_f517").glob("*.extracted.csv"))
        self.assertEqual(len(files), 2)
        self.assertFalse(list(cl.LEARNED_DIR.rglob("*.pcapng")))        # 原始抓包不复制
        for f in files:
            rows = list(csv.DictReader(open(f, encoding="utf-8")))
            self.assertLessEqual(len(rows), 6)
            self.assertTrue(all(r["device"] == "1.5" for r in rows))

    def test_tampered_evidence_rejected(self):
        self.learned()
        f = next((cl.LEARNED_DIR / "captures" / "learned_3554_f517").glob("*.extracted.csv"))
        f.write_text(f.read_text(encoding="utf-8").replace("0ea50b0101", "0ea5ff0101"), encoding="utf-8")
        self.assertFalse(cl.load_all()[0]["ready"])

    def test_no_collections_refused(self):
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 63),
                        (self.cap("b.pcapng", feature_device(41)), 41)], "3554", "F517")
        with self.assertRaises(cl.ConfigError):
            cl.save(r, "M", "mouse", [])

    def test_delete(self):
        self.learned()
        cl.delete("learned:learned_3554_f517")
        self.assertEqual(cl.load_all(), [])
        self.assertFalse((cl.LEARNED_DIR / "captures" / "learned_3554_f517").exists())


class TrayLoadsLearned(Base):
    def test_load_and_reload(self):
        from battery_tray import Monitor
        r = cl.analyze([(self.cap("a.pcapng", feature_device(63)), 63),
                        (self.cap("b.pcapng", feature_device(41)), 41)], "3554", "F517")
        cl.save(r, "Scyrox V8", "mouse", COLS)
        m = Monitor.__new__(Monitor)
        m.devices, m.state, m.readers, m.demo = [], {}, {}, False
        m.builtin_vidpid = {("3057", "2002")}
        m.load_learned()
        self.assertEqual([d["id"] for d in m.devices], ["learned:learned_3554_f517"])
        self.assertEqual(m.devices[0]["source"], "protocol")
        self.assertIn(("3554", "F517"), m.configured_vidpid)       # BatteryHub 和其他模块不再碰它
        self.assertIn(("3057", "2002"), m.configured_vidpid)
        cl.delete("learned:learned_3554_f517")
        import os
        os.utime(cl.LEARNED_FILE, (1, 1))                           # 保证文件时间变了
        m.load_learned()
        self.assertEqual(m.devices, [])
        self.assertNotIn(("3554", "F517"), m.configured_vidpid)


if __name__ == "__main__":
    unittest.main()

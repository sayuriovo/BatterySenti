"""v24.1：BatteryHub 设备对上接收器、重启后接着显示、充电状态。"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from battery_tray import Monitor  # noqa: E402
from core import batteryhub, last_readings  # noqa: E402


def row(key, name):
    return {"key": key, "name": name}


class GuessIds(unittest.TestCase):
    infos = {("1532", "057D"): "Razer BlackShark V3 X HyperSpeed", ("1532", "00E5"): "Razer Viper V4 Pro",
             ("3837", "3033"): "2.4G Dongle", ("1E71", "2101"): "NZXT Lift Elite Wireless Receiver",
             ("1234", "0001"): "Wireless Gaming Receiver"}

    def guess(self, r, excluded=()):
        return batteryhub.guess_ids([r], dict(self.infos), set(excluded))[0]

    def test_pid_in_key(self):
        self.assertEqual(self.guess(row("blackshark:057D", "x"))["pid"], "057D")

    def test_vid_and_pid_in_key(self):
        self.assertEqual(self.guess(row("mchose:3837:3033", "MCHOSE G75"))["pid"], "3033")

    def test_name_match(self):
        r = self.guess(row("nzxt:lift", "NZXT Lift Elite"))
        self.assertEqual((r["vid"], r["pid"]), ("1E71", "2101"))

    def test_generic_words_do_not_match(self):
        self.assertEqual(self.guess(row("foo:bar", "Wireless Gaming Keyboard"))["vid"], "")

    def test_ambiguous_vid_not_guessed(self):
        self.assertEqual(self.guess(row("razer:1532", "Razer"))["vid"], "")

    def test_ignored_devices_never_matched(self):
        self.assertEqual(self.guess(row("blackshark:057D", "x"), {("1532", "057D")})["vid"], "")


class Restore(unittest.TestCase):
    def test_load_only_recent(self):
        with tempfile.TemporaryDirectory() as t, patch.object(last_readings, "FILE", Path(t) / "l.json"):
            now = time.time()
            last_readings.save({"a": {"pct": 50, "charging": None, "at": now - 60},
                                "b": {"pct": 40, "charging": True, "at": now - 7200},
                                "c": {"pct": 999, "at": now}})
            self.assertEqual(set(last_readings.load(now)), {"a"})

    def test_monitor_shows_restored_as_stale_without_alert(self):
        m = Monitor.__new__(Monitor)
        m.demo = False; m.devices = []; m.state = {}; m.check_low = Mock()
        m.restored = {"x": {"pct": 15, "charging": None, "at": time.time() - 120}}
        m._add({"id": "x", "name": "M", "vid": "", "pid": "", "source": "family"})
        st = m.state["x"]
        self.assertEqual(st["pct"], 15); self.assertTrue(st["stale"])
        m.low = 20; m.notify = Mock(); Monitor.check_low(m, {"name": "M", "id": "x"}, st)
        m.notify.assert_not_called()


class ChargeTrend(unittest.TestCase):
    def setUp(self):
        self.m = Monitor.__new__(Monitor)
        self.m.demo = False; self.m.devices = []; self.m.state = {}; self.m.check_low = Mock()
        self.dev = {"id": "z", "name": "Z", "vid": "", "pid": "", "source": "family"}
        self.m._add(self.dev)

    def seq(self, values, charging=None):
        for v in values:
            self.m._record(self.dev, v, charging)
        return self.m.state["z"]

    def test_rising_is_possible_charging(self):
        st = self.seq([40, 41, 44])
        self.assertTrue(st["charging"]); self.assertTrue(st["charging_guess"])

    def test_small_noise_is_not(self):
        st = self.seq([40, 41, 40, 42])
        self.assertFalse(st["charging_guess"])

    def test_falling_again_stops(self):
        st = self.seq([40, 44, 46, 43])
        self.assertFalse(st["charging_guess"]); self.assertFalse(st["charging"])

    def test_real_flag_wins(self):
        st = self.seq([40, 44], charging=False)
        self.assertFalse(st["charging"]); self.assertFalse(st["charging_guess"])


class VaxeeChargingRead(unittest.TestCase):
    def test_second_request_reads_charging(self):
        from core import config, safe_hid
        _, devs = config.load_devices()
        dev = next(d for d in devs if d["id"] == "vaxee_8k_receiver")
        self.assertTrue(dev["ready"], dev["problem"])
        r = safe_hid.SafeReader(dev)
        replies = {0x0B: bytes.fromhex("0ea50b010112"), 0x10: bytes.fromhex("0ea510010101")}
        sent = []
        r.read_raw = lambda req=None, resp=None: (sent.append((req or r.req)["hex"][4:6]),
                                                  replies[int((req or r.req)["hex"][4:6], 16)])[1]
        self.assertEqual(r.read_percent(), (90, True))
        self.assertEqual(sent, ["0b", "10"])

    def test_charging_read_must_match_capture(self):
        from core import config
        raw = json.loads(config.DEVICES_FILE.read_text(encoding="utf-8"))["devices"]
        v = next(d for d in raw if d["id"] == "vaxee_8k_receiver")
        v["battery_read"]["charging_read"]["request"]["hex"] = "0ea51101010000"
        self.assertFalse(config.check_device(v)["ready"])


if __name__ == "__main__":
    unittest.main()


class WidgetBolt(unittest.TestCase):
    def test_bolt_adds_width_and_old_tuples_still_work(self):
        from core.taskbar_widget import render_strip
        plain = render_strip([("mouse", 85, False, False)], 30)
        charging = render_strip([("mouse", 85, False, False, True)], 30)
        stale = render_strip([("mouse", 85, True, False, True)], 30)     # 旧读数不画闪电
        self.assertGreater(charging.width, plain.width)
        self.assertEqual(stale.width, plain.width)

    def test_charging_not_red(self):
        m = Monitor.__new__(Monitor)
        m.settings = {"taskbar_widget": True}; m.low = 20; m.devices = [{"id": "x", "kind": "mouse"}]
        m.state = {"x": {"pct": 10, "charging": True, "charging_guess": False}}
        m.shown = lambda d: True
        self.assertEqual(m.widget_items(), [("mouse", 10, False, False, True, "plain")])   # v1.02 多了图标样子


class DesktopCards(unittest.TestCase):
    def test_render_sizes_and_states(self):
        from core.desktop_widget import render_cards
        items = [("headset", "Razer BlackShark V3 Pro", 16, False, True, None),
                 ("mouse", "VAXEE NP-01S V3 鼠标", 90, False, False, True),
                 ("keyboard", "一个名字特别长特别长特别长的无线键盘", 55, True, False, "guess"),
                 ("gamepad", "Xbox Controller", "中", False, False, None)]
        img = render_cards(items, 1.0)
        self.assertEqual(img.size, (264, 4 * 48 + 3 * 6))
        self.assertEqual(render_cards([], 1.0).size[1], 0)
        self.assertEqual(render_cards(items[:1], 2.0).size, (528, 96))

    def test_items_follow_setting(self):
        m = Monitor.__new__(Monitor)
        m.settings = {"desktop_widget": False}; m.low = 20; m.hidden = set(); m.names = {}
        m.devices = [{"id": "x", "kind": "mouse", "name": "M"}]
        m.state = {"x": {"pct": 10, "charging": False, "present": True}}
        m.name = lambda d: "My mouse"; m.shown = lambda d: True
        self.assertEqual(m.desktop_items(), [])
        m.settings["desktop_widget"] = True
        self.assertEqual(m.desktop_items(), [("mouse", "My mouse", 10, False, True, None)])

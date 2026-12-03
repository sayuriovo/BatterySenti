"""v0.33：读不到电量的设备，用户填续航，按使用时间估算电量。"""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from battery_tray import Monitor  # noqa: E402
from core import manual_battery  # noqa: E402
from core.settings import DEFAULTS, clean  # noqa: E402

CFG = {"manual:1234:ABCD": {"name": "My mouse", "kind": "mouse", "vid": "1234", "pid": "ABCD",
                            "hours": 10, "start_pct": 100, "reset_at": 1000.0}}


class Clean(unittest.TestCase):
    def test_valid_entry_kept_and_normalized(self):
        out = manual_battery.clean({"x": {"name": " M ", "kind": "keyboard", "vid": "1234", "pid": "abcd",
                                          "hours": "70", "start_pct": 80, "reset_at": 5}})
        self.assertEqual(out, {"manual:1234:ABCD": {"name": "M", "kind": "keyboard", "vid": "1234", "pid": "ABCD",
                                                    "hours": 70.0, "start_pct": 80, "reset_at": 5.0}})

    def test_bad_entries_dropped(self):
        bad = {"a": {"vid": "zz", "pid": "1", "hours": 5}, "b": {"vid": "1", "pid": "2", "hours": 0},
               "c": {"vid": "1", "pid": "2", "hours": 5, "start_pct": 0}, "d": "text", "e": {"vid": "1", "pid": "2"}}
        self.assertEqual(manual_battery.clean(bad), {})
        self.assertEqual(manual_battery.clean("nope"), {})

    def test_unknown_kind_becomes_mouse(self):
        out = manual_battery.clean({"x": {"vid": "1", "pid": "2", "hours": 5, "kind": "<script>"}})
        self.assertEqual(out["manual:0001:0002"]["kind"], "mouse")

    def test_settings_clean_uses_it(self):
        self.assertEqual(DEFAULTS["manual"], {})
        out = clean({"manual": {"x": {"vid": "1", "pid": "2", "hours": 5}, "y": {"vid": "1"}}})
        self.assertEqual(list(out["manual"]), ["manual:0001:0002"])


class Tracker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = patch.object(manual_battery, "USAGE_FILE", Path(self.tmp.name) / "manual_usage.json")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_counts_only_while_plugged_in(self):
        t = manual_battery.Tracker(60)
        here = {("1234", "ABCD")}
        t.tick(CFG, here, now=0)
        for i in range(1, 61):                   # 1 小时 = 10 小时续航的 10%
            out = t.tick(CFG, here, now=i * 60)
        self.assertEqual(out["manual:1234:ABCD"][0], 90)
        out = t.tick(CFG, set(), now=3660)       # 拔掉：不扣
        self.assertEqual(out["manual:1234:ABCD"][:2], (90, False))

    def test_long_gap_counts_one_interval(self):
        t = manual_battery.Tracker(60)
        here = {("1234", "ABCD")}
        t.tick(CFG, here, now=0)
        out = t.tick(CFG, here, now=8 * 3600)    # 电脑睡了一晚
        self.assertAlmostEqual(out["manual:1234:ABCD"][2], 120 / 3600)
        self.assertEqual(out["manual:1234:ABCD"][0], 100)

    def test_survives_restart_and_resets_when_charged(self):
        t = manual_battery.Tracker(60)
        here = {("1234", "ABCD")}
        t.tick(CFG, here, now=0)
        t.tick(CFG, here, now=60)
        t2 = manual_battery.Tracker(60)          # 重启：接着算
        t2.tick(CFG, here, now=1000)
        out = t2.tick(CFG, here, now=1060)
        self.assertAlmostEqual(out["manual:1234:ABCD"][2], 120 / 3600)
        charged = {k: dict(v, reset_at=2000.0) for k, v in CFG.items()}
        out = t2.tick(charged, here, now=1120)   # 点了"已充满"：清零
        self.assertEqual(out["manual:1234:ABCD"][2], 0)

    def test_never_below_zero(self):
        self.assertEqual(manual_battery.estimate(CFG["manual:1234:ABCD"], 100 * 3600), 0)

    def test_deleted_entry_forgotten(self):
        t = manual_battery.Tracker(60)
        t.tick(CFG, set(), now=0)
        t.tick({}, set(), now=60)
        self.assertEqual(t.usage, {})


class TrayShowsEstimate(unittest.TestCase):
    def monitor(self, devices=(), state=None):
        m = Monitor.__new__(Monitor)
        m.settings = {"manual": CFG, "poll_seconds": 60, "taskbar_widget": True, "desktop_widget": True,
                      "names": {}}
        m.devices, m.state, m.low, m.demo, m.icon = list(devices), dict(state or {}), 20, False, None
        m.shown = lambda d: True
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(manual_battery, "USAGE_FILE", Path(tmp.name) / "u.json")
        p.start()
        self.addCleanup(p.stop)
        return m

    def poll(self, m, present):
        fake = types.SimpleNamespace(enumerate=lambda: [{"vendor_id": v, "product_id": p} for v, p in present])
        with patch.dict(sys.modules, {"hid": fake}):
            m._poll_manual()

    def test_shown_with_estimate_marks(self):
        m = self.monitor()
        self.poll(m, [(0x1234, 0xABCD)])
        st = m.state["manual:1234:ABCD"]
        self.assertEqual((st["present"], st["pct"], st["estimated"]), (True, 100, True))
        self.assertIn("可能不准", st["note"]["zh"])
        self.assertIn("May be off", st["note"]["en"])
        # 任务栏、桌面卡片、托盘菜单不标"估算"（只在设置时提示可能不准）
        self.assertEqual(m.widget_items(), [("mouse", 100, False, False, None, "plain")])   # v1.02 多了图标样子
        self.assertEqual(m.desktop_items()[0][1:3], ("My mouse", 100))
        self.assertEqual(m.line(m.devices[0]), "My mouse：100%")

    def test_unplugged_is_absent(self):
        m = self.monitor()
        self.poll(m, [])
        self.assertFalse(m.state["manual:1234:ABCD"]["present"])

    def test_real_reader_wins(self):
        real = {"id": "hid:1234:ABCD", "name": "M", "vid": "1234", "pid": "ABCD", "source": "hid", "ready": True}
        m = self.monitor([real], {"hid:1234:ABCD": {"pct": 55, "present": True}})
        self.poll(m, [(0x1234, 0xABCD)])
        self.assertFalse(m.state["manual:1234:ABCD"]["present"])

    def test_low_warning_reminds_to_reset(self):
        m = self.monitor()
        sent = []
        m.notify = lambda title, msg: sent.append(title + msg)
        m.check_low({"id": "manual:1234:ABCD", "name": "My mouse"},
                    {"pct": 10, "charging": None, "warned": False, "estimated": True})
        self.assertIn("已充满", sent[0])


class SettingsWindowApi(unittest.TestCase):
    def test_save_charged_delete_and_bad_input_keeps_old(self):
        import core.settings as cs
        import settings_app as sa
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(cs, "SETTINGS_FILE", Path(tmp.name) / "s.json"), patch.object(sa, "send_command", lambda c: None):
            api = sa.Api()
            api.manual_save("1234:abcd", "Test", "keyboard", 70, 80)
            with self.assertRaises(ValueError):
                api.manual_save("1234:abcd", "T", "mouse", 0.1, 80)
            s = api.manual_charged("manual:1234:ABCD")
            self.assertEqual((s["manual"]["manual:1234:ABCD"]["start_pct"], s["manual"]["manual:1234:ABCD"]["hours"]),
                             (100, 70.0))
            self.assertEqual(api.manual_delete("manual:1234:ABCD")["manual"], {})


if __name__ == "__main__":
    unittest.main()

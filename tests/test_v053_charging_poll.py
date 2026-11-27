"""v0.53：有设备在充电时每 15 秒单独读它们；推断的"可能在充电"10 分钟没再涨就取消。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import battery_tray  # noqa: E402
from battery_tray import Monitor  # noqa: E402


class FakeReader:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def read_percent(self):
        self.calls += 1
        return self.result


def monitor():
    m = Monitor.__new__(Monitor)
    m.demo = False
    m.settings = {"auto_families": False, "auto_hid_standard": False, "names": {}, "hidden_devices": [],
                  "poll_seconds": 300}
    m.devices = [{"id": "vaxee", "name": "VAXEE", "source": "protocol", "vid": "3057", "pid": "2002"},
                 {"id": "atk", "name": "ATK", "source": "protocol", "vid": "373B", "pid": "1048"}]
    m.state = {d["id"]: {"present": True, "pct": 50, "charging": None, "warned": False, "stale": False,
                         "time": None, "note": None} for d in m.devices}
    m.readers = {"vaxee": FakeReader((50, False)), "atk": FakeReader((70, None))}
    m._protocol_last = {}
    m.low = 20
    m.notify = lambda *a: None
    return m


class ChargingPoll(unittest.TestCase):
    def test_nothing_charging_reads_nothing(self):
        m = monitor()
        self.assertFalse(m.poll_charging())
        self.assertEqual(m.readers["vaxee"].calls + m.readers["atk"].calls, 0)

    def test_only_charging_device_is_read_and_unplug_shows_quickly(self):
        m = monitor()
        m.state["vaxee"]["charging"] = True
        with patch("core.safe_hid.is_present", return_value=True):
            self.assertTrue(m.poll_charging())
        self.assertEqual((m.readers["vaxee"].calls, m.readers["atk"].calls), (1, 0))   # 没在充电的不读
        self.assertFalse(m.state["vaxee"]["charging"])                                    # 拔线了：马上变回来

    def test_unplugged_receiver_not_read(self):
        m = monitor()
        m.state["vaxee"].update(charging=True, present=False)
        self.assertFalse(m.poll_charging())


class GuessTimeout(unittest.TestCase):
    def test_guess_ends_after_ten_flat_minutes(self):
        m = monitor()
        t = [1000.0]
        with patch.object(battery_tray.time, "monotonic", lambda: t[0]):
            m._charge_trend("x", 90)
            t[0] += 60
            self.assertTrue(m._charge_trend("x", 96))        # 涨了 6 个点：可能在充电
            t[0] += 60
            self.assertTrue(m._charge_trend("x", 100))
            t[0] += 300
            self.assertTrue(m._charge_trend("x", 100))       # 满了，5 分钟没涨：还算
            t[0] += 400
            self.assertFalse(m._charge_trend("x", 100))      # 超过 10 分钟没涨：取消（满电后拔线的情况）

    def test_drop_still_ends_guess(self):
        m = monitor()
        m._charge_trend("y", 40)
        self.assertTrue(m._charge_trend("y", 45))
        self.assertFalse(m._charge_trend("y", 43))


if __name__ == "__main__":
    unittest.main()

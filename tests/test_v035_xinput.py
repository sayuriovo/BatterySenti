"""v0.35：XInput 空槽位不再显示成手柄和耳机（用户实测：拔掉有线手柄后出现手柄 1、耳机 1–4，全是 60%）。"""
import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import xbox_xinput  # noqa: E402


class FakeXInput:
    """connected：接着手柄的槽位；battery：{(槽位, 类型): (电池类型, 档)}，没写的返回成功 + (0xFF, 2)，模拟实测的怪值。"""
    def __init__(self, connected, battery, wireless=(), headsets=()):
        self.connected, self.battery, self.wireless, self.headsets = connected, battery, set(wireless), set(headsets)

    def XInputGetCapabilities(self, user, _flags, ref):
        caps = ctypes.cast(ref, ctypes.POINTER(xbox_xinput.Capabilities)).contents
        caps.Flags = xbox_xinput.XINPUT_CAPS_WIRELESS if user in self.wireless else 0
        return 0

    def XInputGetAudioDeviceIds(self, user, render, n_render, capture, n_capture):
        if user in self.headsets:
            render.value = "{0.0.0.00000000}.{fake}"
        else:
            ctypes.cast(n_render, ctypes.POINTER(ctypes.c_uint)).contents.value = 0
            ctypes.cast(n_capture, ctypes.POINTER(ctypes.c_uint)).contents.value = 0
        return 0

    def XInputGetState(self, user, _state):
        return 0 if user in self.connected else 1167    # ERROR_DEVICE_NOT_CONNECTED

    def XInputGetBatteryInformation(self, user, devtype, ref):
        info = ctypes.cast(ref, ctypes.POINTER(xbox_xinput.BatteryInfo)).contents
        info.BatteryType, info.BatteryLevel = self.battery.get((user, devtype), (0xFF, 2))
        return 0


class Scan(unittest.TestCase):
    def scan(self, fake):
        xbox_xinput._last_raw.clear()
        with patch.object(xbox_xinput, "_xinput", lambda: fake):
            return xbox_xinput.scan()

    def test_empty_slots_and_unknown_type_ignored(self):
        self.assertEqual(self.scan(FakeXInput(set(), {})), [])

    def test_wired_controller_ignored(self):
        self.assertEqual(self.scan(FakeXInput({0}, {(0, 0): (1, 0), (0, 1): (0, 0)})), [])

    def test_wireless_controller_shown_without_phantom_headsets(self):
        out = self.scan(FakeXInput({0}, {(0, 0): (2, 3), (0, 1): (0, 0)}, wireless={0}))
        self.assertEqual([(d["id"], d["pct"]) for d in out], [("xinput:0:0", 100)])

    def test_v036_wired_reports_fake_battery(self):
        # 用户实测：有线手柄、没插耳机，手柄和耳机都报"有电池、中档"
        fake = FakeXInput({0}, {(0, 0): (2, 2), (0, 1): (2, 2)})
        self.assertEqual(self.scan(fake), [])

    def test_v036_headset_only_when_plugged(self):
        fake = FakeXInput({0}, {(0, 0): (3, 1), (0, 1): (2, 2)}, wireless={0})
        self.assertEqual([d["id"] for d in self.scan(fake)], ["xinput:0:0"])
        fake.headsets = {0}
        self.assertEqual([d["id"] for d in self.scan(fake)], ["xinput:0:0", "xinput:0:1"])

    def test_raw_values_go_to_battery_log(self):
        with self.assertLogs("battery", "INFO") as cm:
            self.scan(FakeXInput({0}, {(0, 0): (2, 2), (0, 1): (2, 2)}))
        self.assertTrue(any("XInput 槽位 1" in line for line in cm.output))

    def test_unknown_type_on_connected_slot_ignored(self):
        self.assertEqual(self.scan(FakeXInput({0}, {(0, 0): (0xFF, 2)})), [])


if __name__ == "__main__":
    unittest.main()

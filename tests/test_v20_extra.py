"""v20：自己实现的三个新设备（协议资料来自 HaloBattery），以及它们和扩展引擎的分工。不需要硬件。"""
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import alienware_kb, keychron_m5, logitech_centurion as lc, families
from battery_tray import Monitor


class FakeCenturion:
    """模拟 G PRO X 2 接收器：接收器上 FeatureSet 在索引 1、桥(0x0003)在第 3 个功能；
    耳机上 FeatureSet 在索引 1、电池(0x0104)在第 4 个功能。"""
    def __init__(self, level=72, state=1, headset_on=True, battery_feature=True, noise=True):
        self.level, self.state, self.on, self.battery, self.noise = level, state, headset_on, battery_feature, noise
        self.queue, self.sent = [], []
        self.rx_features = [0x0000, 0x0001, 0x0100, 0x0003, 0x010A]
        self.hs_features = [0x0000, 0x0001, 0x0100, 0x0005, 0x0104 if battery_feature else 0x0200]

    def reply(self, payload):
        f = [0x51, len(payload) + 1, 0] + list(payload)
        self.queue.append(f + [0] * (64 - len(f)))

    def write(self, data):
        data = list(data); self.sent.append(data)
        assert data[0] == 0x51 and len(data) == 64
        n = data[1]; p = data[3:2 + n]
        if self.noise:
            self.queue.append([0x51, 0x04, 0, 0x09, 0x00, 0x00] + [0] * 58)   # 无关的推送
        if p[0] == 3 and p[1] == 0x11:          # 桥：先确认，再（耳机开着时）回答
            sub = p[4:]
            self.reply([3, 0x11])
            if not self.on:
                return len(data)
            idx, fn, params = sub[1], sub[2], sub[3:]
            if idx == 0 and fn == 0x01:
                data_ = [1]
            elif idx == 1 and fn == 0x01:
                data_ = [len(self.hs_features)]
            elif idx == 1 and fn == 0x11:
                f = self.hs_features[params[0]]; data_ = [0, f >> 8, f & 0xFF]
            elif idx == 4 and fn == 0x01 and self.battery:
                data_ = [self.level, 0, self.state]
            else:
                self.reply([3, 0x10, 0, 3, 0, 0xFF, idx, fn]); return len(data)
            self.reply([3, 0x10, 0, 3 + len(data_), 0, idx, fn] + data_)
            return len(data)
        idx, fn, params = p[0], p[1], p[2:]
        if data[:10] == lc.LEGACY:
            self.reply([0x00])
            self.queue.append([0x51, 0x0B, 0, 0, 0, 0, 0, 0, 0x04, 0, 55, 0, 0x02] + [0] * 51)
            return len(data)
        if idx == 0 and fn == 0x01:
            self.reply([0, 0x01, 1])
        elif idx == 1 and fn == 0x01:
            self.reply([1, 0x01, len(self.rx_features)])
        elif idx == 1 and fn == 0x11:
            f = self.rx_features[params[0]]; self.reply([1, 0x11, 0, f >> 8, f & 0xFF])
        else:
            self.reply([0xFF, idx, fn, 0x05])
        return len(data)

    def read(self, n, timeout):
        return self.queue.pop(0) if self.queue else []


def fast_clock():
    t = [0.0]
    def clock():
        t[0] += 0.01
        return t[0]
    return clock


class Centurion(unittest.TestCase):
    def read(self, fake):
        dev = lc.CenturionHeadset("046D", "0AF7", "G PRO X 2", [dict(usage_page=0xFFA0, usage=1, path=b"p")])
        with patch.object(lc.Session, "__init__", lambda s, h, clock=None: (setattr(s, "h", h), setattr(s, "clock", fast_clock()))[0]):
            return dev, dev.query(fake)

    def test_discovery_and_battery(self):
        dev, got = self.read(FakeCenturion(level=72, state=1))
        self.assertEqual(got, (72, True)); self.assertEqual(dev.known[0], 3); self.assertEqual(dev.known[1][0x0104], 4)

    def test_on_battery_and_full(self):
        self.assertEqual(self.read(FakeCenturion(level=40, state=0))[1], (40, False))
        self.assertEqual(self.read(FakeCenturion(level=100, state=3))[1], (100, True))

    def test_out_of_range_refused(self):
        self.assertIsNone(self.read(FakeCenturion(level=101))[1])

    def test_headset_off_gives_no_reading(self):
        self.assertEqual(self.read(FakeCenturion(headset_on=False))[1], (None, None))

    def test_legacy_request_without_0104(self):
        self.assertEqual(self.read(FakeCenturion(battery_feature=False))[1], (55, True))

    def test_only_reads(self):
        fake = FakeCenturion(); self.read(fake)
        for f in fake.sent:
            p = f[3:2 + f[1]]
            fn = p[1] if p[0] != 3 else p[4 + 2]
            self.assertIn(fn & 0xF0, (0x00, 0x10), f)       # 只有函数 0（读）和 0x10（列功能）

    def test_frame_helpers(self):
        self.assertIsNone(lc.unpack([0x52, 3, 0, 1, 2])); self.assertIsNone(lc.unpack([0x51, 99, 0, 1]))
        self.assertEqual(lc.unpack([0x51, 3, 0, 7, 8, 9]), [7, 8])


class SimpleModules(unittest.TestCase):
    def test_alienware(self):
        req = alienware_kb.request(); self.assertEqual(list(req[:3]), [0x00, 0x0E, 0xA1]); self.assertEqual(len(req), 65)
        self.assertEqual(alienware_kb.parse([0x0E, 0xA1, 37, 0x04]), (37, True))
        self.assertEqual(alienware_kb.parse([0x00, 0x0E, 0xA1, 37, 0x00]), (37, False))
        for bad in ([0x0E, 0xA2, 37, 0], [0x0E, 0xA1, 120, 0], [0x0E, 0xA1]):
            self.assertIsNone(alienware_kb.parse(bad))
        h = Mock(); h.send_feature_report.return_value = 65; h.read.side_effect = [[0x55] * 8, [0x0E, 0xA1, 64, 0]]
        dev = alienware_kb.AlienwareKeyboard("413C", "211D", "kb", [dict(usage_page=0xFF00, path=b"x")])
        self.assertEqual(dev.query(h), (64, False))

    def test_keychron_m5(self):
        r = [0xB4, 0x06] + [0] * 62; r[20] = 81
        self.assertEqual(keychron_m5.parse(r), (81, None))
        r[20] = 150; self.assertIsNone(keychron_m5.parse(r))
        self.assertIsNone(keychron_m5.parse([0xB4, 0x07] + [0] * 62))
        dev = keychron_m5.KeychronM5("3434", "D048", "M5", [dict(interface_number=2, usage_page=1, path=b"a"),
                                                         dict(interface_number=4, usage_page=0xFF60, path=b"b")])
        self.assertEqual(dev.candidate_paths(), [b"b"])


class Integration(unittest.TestCase):
    def test_extra_ids_are_known_and_excluded_from_engine(self):
        ids = families.extra_vidpids()
        self.assertTrue({("046D", "0AF7"), ("413C", "211D"), ("3434", "D048"), ("1532", "0555"),
                         ("3367", "1961"), ("04A5", "800A")} <= ids)
        self.assertNotIn(("373B", "12AE"), ids)                     # 禁止列表里的键盘
        self.assertTrue(ids <= families.known_vidpids())
        m = Monitor.__new__(Monitor)
        m.demo = False; m.devices = []; m.state = {}; m.configured_vidpid = {("1532", "0577")}
        m.engine = Mock(); m.engine.poll.return_value = ([], True)
        m.engine_claimed = set(); m.headset_claimed = set(); m.hid_devices = {}; m.settings = {"auto_chip": True}
        m._poll_engine()
        sent = m.engine.poll.call_args.args[0]
        # 只传插着的设备（BatteryHub 的忽略列表最多 1024 字符）；插着的品牌设备在 _claim 时加入，见上面两个测试
        self.assertEqual(sent, {("1532", "0577")})

    def test_extra_devices_survive_engine_poll(self):
        m = Monitor.__new__(Monitor)
        m.demo = False; m.devices = []; m.state = {}; m.configured_vidpid = set(); m.family_objs = {}
        m.check_low = Mock(); m.settings = {"auto_chip": True}
        fake = Mock(); fake.id = "alienware_kb:413C:211D"; fake.name = "kb"; fake.kind = "keyboard"
        fake.vid, fake.pid, fake.infos = "413C", "211D", [dict(path=b"x")]; fake.read.return_value = (37, False)
        mod = Mock(); mod.discover.return_value = [fake]
        with patch("core.families.extra_modules", return_value=[mod]):
            m._poll_extra_families()
        self.assertEqual(m.state[fake.id]["pct"], 37)
        m.engine = Mock(); m.engine.poll.return_value = ([], True)
        m.engine_claimed = set(); m.headset_claimed = set(); m.hid_devices = {}
        m._poll_engine()                                           # 引擎轮询不能把它标成不在
        self.assertTrue(m.state[fake.id]["present"]); self.assertEqual(m.devices[0]["source"], "extra")


if __name__ == "__main__":
    unittest.main()

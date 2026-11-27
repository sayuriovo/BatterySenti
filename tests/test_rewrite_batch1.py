"""重写第一批：雷蛇耳机、WLmouse/G-Wolves/LAMZU、VAXEE、卓威、DAREU/iRocks/XM2we、HyperX Haste 2。
全部用假设备测试报文格式和解析，不需要硬件。"""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import razer_headsets as rh, feature83 as f83, vaxee_mouse as vx, zowie_mouse as zw, compx_split as cs, hyperx_haste as hx


class Fake:
    """按写入的内容决定回复。responder(写入的 bytes) -> 要排队的回复列表。"""
    def __init__(self, responder=None, feature=None):
        self.responder, self.feature = responder, feature
        self.writes, self.features, self.queue = [], [], []
    def write(self, data):
        data = list(data); self.writes.append(data)
        if self.responder:
            self.queue += self.responder(data) or []
        return len(data)
    def read(self, n, timeout=0):
        return self.queue.pop(0) if self.queue else []
    def send_feature_report(self, data):
        self.features.append(list(data)); return len(data)
    def get_feature_report(self, rid, n):
        return self.feature(self.features[-1]) if self.feature else []
    def open_path(self, p): pass
    def close(self): pass
    def get_report_descriptor(self): return []


def headset(pid, pages=(0xFF00,)):
    infos = [dict(usage_page=p, path=b"p%d" % i) for i, p in enumerate(pages)]
    return rh.RazerHeadset("1532", pid, rh.MODELS[pid], infos)


class RazerPA(unittest.TestCase):
    def responder(self, level=62, charge=1, answer=True):
        def r(d):
            if d[10] == 0xE1 or not answer:
                return []
            out = [0] * 64; out[0] = 2; out[12] = d[10]; out[13] = 1; out[14] = 1
            out[15] = level if d[10] == 0x21 else charge
            return [[0x55] * 64, out]
        return r

    def test_battery_and_remote_mode_closed(self):
        h = Fake(self.responder())
        self.assertEqual(headset("0555").query(h), (62, True))
        last = h.writes[-1]; self.assertEqual((last[10], last[11]), (0xE1, 0))
        self.assertTrue(all(w[5:7] == [0x50, 0x41] for w in h.writes))

    def test_no_answer_still_closes_remote_mode(self):
        h = Fake(self.responder(answer=False))
        self.assertIsNone(headset("0583").query(h))
        self.assertEqual((h.writes[-1][10], h.writes[-1][11]), (0xE1, 0))

    def test_out_of_range(self):
        self.assertIsNone(headset("0556").query(Fake(self.responder(level=101))))


class RazerOthers(unittest.TestCase):
    def test_barracuda_pro(self):
        def r(d):
            if d[8] == 0xE1:
                return []
            out = [0] * 64; out[0], out[1], out[3], out[4] = 1, 0x80, 0x50, 0x49
            out[13], out[14], out[15], out[16] = d[8], 1, 1, 34 if d[8] == 0x21 else 0
            return [out]
        h = Fake(r)
        self.assertEqual(headset("053A").query(h), (34, False))
        self.assertEqual(h.writes[-1][9], 0)          # 远程模式关

    def test_v2_2020_states(self):
        base = [0xFF, 0x0F, 0x05, 0xFE, 0x12, 0x04, 0x1F, 0x08, 0x05, 3, 5]
        def feature(state, level):
            return lambda req: base + [state, 0x0E, 0xA0, level] + [0] * 49
        for state, level, want in ((0x01, 50, (50, False)), (0x09, 80, (None, True)), (0x06, 100, (100, True)), (0x77, 30, (30, None))):
            h = Fake(feature=feature(state, level))
            with patch("core.razer_headsets.time.sleep"):
                self.assertEqual(headset("0528").query(h), want)
            self.assertEqual(h.features[0][:9], [0xFF, 0x0A, 0x00, 0xFD, 0x04, 0x12, 0xF1, 0x02, 0x05])
        h = Fake(feature=lambda req: [0xFF, 0x01, 0, 0xFE] + [0] * 60)       # 耳机关机：不是完整回复
        with patch("core.razer_headsets.time.sleep"):
            self.assertIsNone(headset("0528").query(h))

    def test_v3_checksum_and_rate_limit(self):
        f = rh.v3_frame(0x80, 0x21)
        x = 0
        for b in f[:62]:
            x ^= b
        self.assertEqual(f[62], x); self.assertEqual((f[0], f[2], f[6], f[9], f[10]), (2, 0x60, 4, 0x80, 0x21))
        def r(d):
            if d[9] != 0x80:
                return []
            out = [0] * 64; out[0], out[10], out[11], out[13] = 2, d[10], 1, 97 if d[10] == 0x21 else 0
            return [out]
        dev = headset("057A", pages=(0xFF14,))
        h = Fake(r)
        self.assertEqual(dev.query(h), (97, False))
        calls = []
        with patch.object(rh.Device, "read", lambda self: calls.append(1) or (97, False)):
            dev.read(); dev.read()
        self.assertEqual(len(calls), 1)                 # 5 分钟内只真正查一次


class Feature83(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(f83.parse_new([0, 0xA1, 0, 2, 2, 0, 0x83, 1, 76]), (76, True))
        self.assertEqual(f83.parse_new([0xA1, 0, 2, 2, 0, 0x83, 0, 40]), (40, False))
        self.assertEqual(f83.parse_new([0, 0xA4, 0, 2, 2, 0, 0x83, 0, 40]), (None, None))
        self.assertIsNone(f83.parse_new([0, 0xA1, 0, 2, 2, 0, 0x84, 0, 40]))
        self.assertIsNone(f83.parse_new([0, 0xA1, 0, 2, 2, 0, 0x83, 0, 140]))
        self.assertEqual(f83.parse_old([0, 0xA1, 2, 0x8F, 0, 0, 55]), (55, False))

    def test_requests(self):
        r = f83.new_request(); self.assertEqual((len(r), r[3], r[4], r[6]), (65, 2, 2, 0x83))
        r = f83.old_request(False); self.assertEqual(list(r[:5]), [0, 0, 2, 0x8F, 1])
        self.assertEqual(f83.old_request(True)[4], 0)

    def test_wired_counts_as_charging(self):
        dev = f83.Feature83Mouse("33E4", "5804", "HSK Pro ACE", [], f83.OLD, True, [b"x"])
        h = Fake(feature=lambda req: [0, 0xA1, 2, 0x8F, 0, 0, 88])
        with patch("core.feature83.time.sleep"):
            self.assertEqual(dev.query(h), (88, True))

    def test_gwolves_only_64_byte_feature_collection(self):
        class D(Fake):
            def get_report_descriptor(self):
                return self.desc
        good = bytes.fromhex("06ffff0901a1010902 1500 26ff00 7508 9540 b102 c0".replace(" ", ""))
        short = bytes.fromhex("06ffff0901a1010902 1500 26ff00 7508 9520 b102 c0".replace(" ", ""))
        devs = {}
        def make():
            d = D(); return d
        infos = [dict(usage_page=0xFFFF, path=b"good"), dict(usage_page=0xFFFF, path=b"short"), dict(usage_page=1, path=b"m")]
        class H(D):
            def open_path(self, p): self.desc = list(good if p == b"good" else short)
        with patch("core.feature83.enumerate_vid", side_effect=lambda v: {"3854": infos} if v == "33E4" else {}), \
             patch("core.feature83.hid") as fake_hid:
            fake_hid.device = H
            found = f83.discover(set())
        self.assertEqual([d.candidate_paths() for d in found], [[b"good"]])


class Vaxee(unittest.TestCase):
    def test_read(self):
        def feature(req):
            return [0x0E, 0xA5, req[2], 1, 1, 18 if req[2] == 0x0B else 1] + [0] * 58
        h = Fake(feature=feature)
        dev = vx.VaxeeMouse("3057", "2001", "VAXEE", [dict(usage_page=0xFF05, path=b"v")])
        with patch("core.vaxee_mouse.time.sleep"):
            self.assertEqual(dev.query(h), (90, True))
        self.assertEqual(h.features[0][:5], [0x0E, 0xA5, 0x0B, 1, 1])

    def test_wrong_echo_and_range(self):
        with patch("core.vaxee_mouse.time.sleep"):
            self.assertIsNone(vx.VaxeeMouse("3057", "1", "", []).query(Fake(feature=lambda r: [0x0E, 0xA5, 0x10, 1, 1, 18])))
            self.assertIsNone(vx.VaxeeMouse("3057", "1", "", []).query(Fake(feature=lambda r: [0x0E, 0xA5, r[2], 1, 1, 25])))


class Zowie(unittest.TestCase):
    def test_cw_sends_only_a5_03(self):
        h = Fake(lambda d: [[0x10, 0x0F, 77, 0xEC]])
        dev = zw.ZowieCW("04A5", "8006", "EC", [dict(usage_page=0xFF00, path=b"z")], False)
        self.assertEqual(dev.query(h), (77, None))
        self.assertEqual(len(h.writes), 1); self.assertEqual(h.writes[0][:3], [0x00, 0xA5, 0x03])
        self.assertNotIn(0x09, [w[2] for w in h.writes])
        self.assertEqual(zw.parse_cw([0, 0, 50, 0xEC]), (None, None))      # 没连上

    def test_dw(self):
        self.assertEqual(zw.parse_dw([0x09, 0x01, 0x80, 0, 0xC8]), (zw.millivolts_to_percent(3840), None))
        self.assertIsNone(zw.parse_dw([0x09, 0xE6, 0x80, 0, 0xC8]))
        self.assertIsNone(zw.parse_dw([0x09, 0x01, 0x80, 0, 0xC7]))
        self.assertEqual(zw.millivolts_to_percent(4200), 100); self.assertEqual(zw.millivolts_to_percent(3300), 0)
        self.assertEqual(zw.millivolts_to_percent(3830), 50)


class SplitCompx(unittest.TestCase):
    def pair(self, online=1, level=55, charging=0, header=0x09):
        feat = Fake(); inp = Fake()
        def send(data):
            feat.features.append(list(data))
            r = [header, data[1]] + [0] * 15
            r[6] = online if data[1] == 3 else level
            r[7] = charging if data[1] == 4 else 0
            r[16] = cs.checksum(r)
            inp.queue += [[0xEE] * 17, r]
            return 17
        feat.send_feature_report = send
        inp.read = lambda n, t=0: inp.queue.pop(0) if inp.queue else []
        return feat, inp

    def test_irocks_offline_does_not_read_cache(self):
        dev = cs.SplitCompxMouse("14A5", "C009", "M31R", [], "irocks")
        feat, inp = self.pair(online=0)
        self.assertEqual(dev.exchange(feat, inp), (None, None))
        self.assertEqual([f[1] for f in feat.features], [3])

    def test_irocks_online(self):
        feat, inp = self.pair()
        self.assertEqual(cs.SplitCompxMouse("14A5", "C009", "", [], "irocks").exchange(feat, inp), (55, False))

    def test_xm2we_battery_first_and_charging_keeps_online(self):
        feat, inp = self.pair(online=0, level=90, charging=1, header=0x09)
        self.assertEqual(cs.SplitCompxMouse("3367", "1961", "", [], "xm2we").exchange(feat, inp), (90, True))
        self.assertEqual([f[1] for f in feat.features], [4])
        feat, inp = self.pair(online=0, level=90, charging=0)
        self.assertEqual(cs.SplitCompxMouse("3367", "1961", "", [], "xm2we").exchange(feat, inp), (None, None))

    def test_checksum_and_request(self):
        r = cs.request(4); self.assertEqual((r[0], r[1], r[16]), (8, 4, 0x49))
        bad = [9, 4] + [0] * 14 + [0]
        self.assertFalse(cs.valid(bad, 4))

    def test_pair_needs_exactly_one_of_each(self):
        infos = [dict(usage_page=0xFF02, usage=2, path=b"a"), dict(usage_page=0xFF01, usage=0, path=b"b")]
        self.assertEqual(cs.SplitCompxMouse("260D", "1074", "", infos, "dareu").pair(), (b"a", b"b"))
        self.assertIsNone(cs.SplitCompxMouse("260D", "1074", "", infos + [dict(usage_page=0xFF01, usage=0, path=b"c")], "dareu").pair())


class Haste(unittest.TestCase):
    def test_read(self):
        def r(d):
            if d[0] == 0x52:
                return [[0x53, 0x01, 1] + [0] * 61]
            return [[0x51, 0x02, 64, 1] + [0] * 60]
        dev = hx.HasteMouse("03F0", "0D97", "Haste", [])
        with patch("core.hyperx_haste.time.sleep"):
            self.assertEqual(dev.query(Fake(r)), (64, True))
            self.assertEqual(dev.query(Fake(lambda d: [[0x53, 0x01, 0] + [0] * 61])), (None, None))


if __name__ == "__main__":
    unittest.main()


class Coexistence(unittest.TestCase):
    def test_python_family_devices_survive_engine_and_are_excluded(self):
        from unittest.mock import Mock
        from battery_tray import Monitor
        m = Monitor.__new__(Monitor)
        m.demo = False; m.devices = []; m.state = {}; m.configured_vidpid = set(); m.family_objs = {}
        m.check_low = Mock(); m.settings = {"auto_chip": True}
        fake = Mock(); fake.id = "pulsar_family:3554:F5D5"; fake.name = "M600"; fake.kind = "mouse"; fake.chip = True
        fake.vid, fake.pid, fake.infos = "3554", "ABCD", [dict(path=b"x")]; fake.read.return_value = (70, False)
        mod = Mock(); mod.discover.return_value = [fake]
        with patch("core.families.simple_modules", return_value=[mod]), patch("core.pulsar_family.chip_enabled", True):
            m._poll_simple_families()
        m.engine = Mock(); m.engine.poll.return_value = ([], True)
        m.engine_claimed = set(); m.headset_claimed = set(); m.hid_devices = {}
        m._poll_engine()
        self.assertIn(("3554", "ABCD"), m.engine.poll.call_args.args[0])     # 芯片识别认领的也排除
        self.assertTrue(m.state[fake.id]["present"]); self.assertEqual(m.state[fake.id]["pct"], 70)

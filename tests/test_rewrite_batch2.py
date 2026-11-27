"""重写第二批的报文格式和解析。不需要硬件。"""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import small_mice as sm, mchose_mouse as mc, rongyuan as ry, rapoo_mouse as rp, pulsar_sonix as ps, compx_split as cs, feature83 as f83
from tests.test_rewrite_batch1 import Fake


def mouse(style, vid, pid, name="m"):
    return sm.SmallMouse(vid, pid, name, [], style)


class Small(unittest.TestCase):
    def setUp(self):
        p = patch("core.small_mice.time.sleep"); p.start(); self.addCleanup(p.stop)

    def test_sinowealth(self):
        def feat(req):
            return [5, req[1], 1 if req[1] == 0x80 else 0x11, 57, 0, 0, 0, 0]
        self.assertEqual(mouse("sinowealth", "258A", "002F").query(Fake(feature=feat)), (57, None))
        self.assertEqual(mouse("sinowealth", "258A", "002F").query(Fake(feature=lambda r: [5, r[1], 0, 0, 0, 0, 0, 0])), (None, None))

    def test_zenith(self):
        def r(d):
            out = [8, 4, 0, 0, 0, 0, 77, 1, 0x0F, 0xA0] + [0] * 6 + [0]
            out[16] = (0x55 - sum(out[:16])) & 0xFF
            return [out]
        h = Fake(r)
        self.assertEqual(mouse("zenith", "260D", "1114").query(h), (77, True))
        self.assertEqual(h.writes[0][-1], 0x49)

    def test_sprime_full_and_offline(self):
        def feat(full, online):
            return lambda req: [5, 0x15, 0, 0, 0, 0, 0, 0, 0, 80, 1, full, online]
        self.assertEqual(mouse("sprime", "1915", "AC1C").query(Fake(feature=feat(1, 1))), (100, False))
        self.assertIsNone(mouse("sprime", "1915", "AC1C").query(Fake(feature=feat(0, 0))))
        self.assertEqual(mouse("sprime", "1915", "AC11", "（有线）").query(Fake(feature=feat(0, 0))), (80, True))

    def test_icarus_evision_coolermaster(self):
        self.assertEqual(mouse("icarus", "7768", "6434").query(Fake(lambda d: [[6, 5, 0x26] + [0] * 10 + [90]])), (90, None))
        def ev(d):
            return [[4, d[1], d[2], 0x1A, 2, 0, 0, 0, 97, 0]]
        self.assertEqual(mouse("evision", "320F", "226F").query(Fake(ev)), (97, False))
        cm = mouse("coolermaster", "2516", "01B7", "Cooler Master 无线鼠标")
        self.assertEqual(cm.query(Fake(lambda d: [[0x47, 0x81, 0x50] + [0] * 7 + [66, 1, 1]])), (66, True))
        self.assertEqual(cm.name, "Cooler Master MM712")

    def test_scyrox_active_profile(self):
        frames = []
        for prof in range(4):
            f = [0] * 64; f[0], f[1], f[3], f[4], f[5], f[7], f[20] = 8, 1, 1, prof, 1 if prof == 1 else 9, 3, 40 + prof
            frames.append(f)
        end = [0] * 64; end[0], end[1] = 8, 1
        self.assertEqual(mouse("scyrox", "395A", "0006").query(Fake(lambda d: frames + [end])), (41, None))

    def test_mchose_g3_niceboy(self):
        self.assertEqual(mouse("mchose_g3", "3837", "4245").query(Fake(lambda d: [[0xAA, 0x30] + [0] * 6 + [55, 1]])), (55, True))
        nb = mouse("niceboy", "248A", "FA02")
        self.assertEqual(nb.query(Fake(lambda d: [[5, 0x49, 0xFA, 0x48, 0xEA, 0x03, 0x00]])), (90, False))
        self.assertEqual(nb.query(Fake(lambda d: [[5, 0x49, 0xFA, 0x48, 0, 0, 0]])), (None, None))

    def test_raigor_chimera(self):
        self.assertEqual(mouse("raigor", "1EA7", "0066").query(Fake(lambda d: [[0xB5, 5, 0x90, 4, 1, 2, 3, 4], [0xB5, 5, 0x94, 4, 0x35, 9, 64, 0x38]])), (64, None))
        def ch(d):
            r = [8, d[1], 0, 0, 0, 2 if d[1] == 4 else 1, 72, 1, 0, 0] + [0] * 6 + [0]
            r[16] = sm.compx_sum(r)
            return [r]
        self.assertEqual(mouse("chimera", "3554", "F512").query(Fake(ch)), (72, True))

    def test_machenike_eweadn(self):
        st = [0x51, 0x06, 0, 0, 0x8A, 0x24, 0x4E, 0xFF, 0, 0, 0x09, 66, 1] + [0] * 8
        self.assertEqual(mouse("machenike", "248A", "FF4C").query(Fake(feature=lambda r: st)), (66, True))
        def ew(req):
            data = [1] if req[5] == 0x47 else [0x80 | 45]
            return [3, 0x50, 0, len(data), 0, req[6]] + data + [0] * 10
        h = Fake(feature=ew)
        self.assertEqual(mouse("eweadn", "372E", "103D").query(h), (45, True))
        self.assertEqual(h.features[0][1], sum(h.features[0][1:]) - h.features[0][1] & 0xFF)

    def test_akko_and_darkrim(self):
        q = sm.ff1c_status_query(); self.assertEqual((q[0], q[3], q[4], q[7], q[1] | q[2] << 8), (4, 0x1A, 3, 0x55, 0x1A + 3 + 0x55))
        self.assertEqual(mouse("akko", "38EE", "000C").query(Fake(lambda d: [[4, 0, 0, 0x1A, 0, 0, 0, 0, 77, 0]])), (77, False))
        req = sm.darkrim_request(3)
        self.assertEqual(req[:3], bytes([0, 0xFE, 3]))
        body = [0xFE, 3, 0x10, 0, 2, 0, 0, 3, 0, 1, 1, 0x80 | 52]
        crc = sm.crc16_ccitt(body)
        self.assertEqual(sm.darkrim_parse(body + [crc >> 8, crc & 0xFF], 3), (52, True))
        self.assertIsNone(sm.darkrim_parse(body + [crc >> 8, (crc + 1) & 0xFF], 3))
        self.assertEqual(sm.crc16_ccitt(b"123456789"), 0x29B1)          # CRC-16/CCITT-FALSE 标准校验值


class Others(unittest.TestCase):
    def test_mchose_inverted(self):
        r = mc.request(); self.assertEqual((r[0], r[1], len(r)), (0x12, 0xF9, 65)); self.assertTrue(all(b == 0xFF for b in r[2:]))
        payload = [0x53, 0x52, 0x31, 0, 1, 2, 3, 4, 9, 88, 1]
        reply = [0x12, 0xF9] + [b ^ 0xFF for b in payload]
        self.assertEqual(mc.parse(reply, {0x5253}), (88, True))
        self.assertEqual(mc.parse([0x12, 0xF9] + [0xFF] * 11, {0x5253}), (None, None))
        self.assertIsNone(mc.parse(reply, {0x3837}))

    def test_rongyuan(self):
        dev = ry.RongyuanReceiver("3151", "402D", "x", [], "2.4G Wireless Receiver")
        with patch("core.rongyuan.time.sleep"):
            self.assertEqual(dev.query(Fake(feature=lambda r: [0, 1, 0, 70, 1, 0, 0])), (70, None))
            self.assertEqual(dev.name, "Attack Shark R3"); self.assertEqual(dev.kind, "mouse")
            self.assertEqual(dev.query(Fake(feature=lambda r: [0, 1, 55, 0, 0, 1, 0])), (55, None))
            self.assertEqual(dev.kind, "keyboard")
        self.assertEqual(ry.brand("AJAZZ 2.4G 8K"), "AJAZZ")
        self.assertIn(("3151", "402D"), ry.vidpids())

    def test_rapoo_decode(self):
        self.assertEqual(rp.decode([7, 0x00, 0, 0, 0, 0, 0, 1, 64], False), (64, False, "receiver"))
        self.assertEqual(rp.decode([7, 0x02, 0, 0, 0, 0, 0, 2, 64], False), (64, True, "cable"))
        self.assertIsNone(rp.decode([7, 0x00, 0, 0, 0, 0, 0, 0, 64], False))
        self.assertEqual(rp.decode([0xBB, 0xB0, 0x71, 0x84, 3, 2, 0x7F], True), (None, True, None))
        self.assertEqual(rp.decode([0xBB, 0xB0, 0x71, 0x84, 3, 1, 100], True), (100, False, None))
        self.assertIsNone(rp.decode([0xBB, 0xB0, 0x71, 0x84, 3, 1, 100], False))

    def test_pulsar_sonix_and_link8k(self):
        r = ps.sonix_request(); self.assertEqual((r[0], r[2], r[3], r[4], r[63] | r[64] << 8), (0, 8, 0x81, 1, 0x08 + 0x81 + 1))
        seq = [[0, 2, 8, 0x81, 1, 0, 0, 0], [0, 1, 8, 0x81, 1, 0, 0, 71]]
        dev = ps.PulsarOther("3710", "5402", "x", [])
        with patch("core.pulsar_sonix.time.sleep"):
            self.assertEqual(dev.query(Fake(feature=lambda req: seq.pop(0) + [0] * 57)), (71, None))
        def link(d):
            out = [8, 4, 0, 0, 0, 0, 83, 0, 0x0F, 0xA0] + [0] * 7
            out[16] = (0x55 - sum(out[:16])) & 0xFF
            return [out]
        self.assertEqual(ps.PulsarOther("3710", "5501", "x", []).query(Fake(link)), (83, False))

    def test_areson_level_scale(self):
        feat, inp = Fake(), Fake()
        def send(data):
            r = [9, 4, 0, 0, 0, 0, 8, 1] + [0] * 8 + [0]; r[16] = cs.checksum(r)
            inp.queue.append(r); return 17
        feat.send_feature_report = send
        self.assertEqual(cs.SplitCompxMouse("25A7", "FA07", "", [], "areson").exchange(feat, inp), (80, True))

    def test_lamzu_names_and_zero(self):
        self.assertEqual(f83.LAMZU_NAMES[("37B0", "0017")], "LAMZU Thorn")
        dev = f83.Feature83Mouse("37B0", "0019", "Thorn", [], f83.NEW, False, [b"x"])
        with patch("core.feature83.time.sleep"):
            self.assertEqual(dev.query(Fake(feature=lambda r: [0, 0xA1, 0, 2, 2, 0, 0x83, 0, 0])), (None, None))


if __name__ == "__main__":
    unittest.main()


class Ninjutso(unittest.TestCase):
    def test_sora_zero_is_full_and_ten(self):
        with patch("core.small_mice.time.sleep"):
            sora = mouse("sora", "1915", "AE1C")
            self.assertEqual(sora.query(Fake(feature=lambda r: [5, 0x15, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1])), (100, True))
            def ten(req):
                return [6, req[1], 0, 0, 0, 0, 0, 0, {0x13: 1, 0x12: 63, 0x11: 0}[req[1]]] + [0] * 7
            self.assertEqual(mouse("ninjutso_ten", "093A", "EB01").query(Fake(feature=ten)), (63, False))

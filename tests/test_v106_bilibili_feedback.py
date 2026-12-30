"""v1.06：B 站评论里的反馈。蓝牙耳机不显示、刚连上的设备点刷新不出来、雷柏 VT7 认到了但没有电量。"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import battery_tray as bt
from core import bluetooth as b, rapoo_mouse as rp
from core.batteryhub import normalize

ADDR = "AABBCCDDEEFF"
ROOT = rf"BTHENUM\DEV_{ADDR}\7&1A2B3C4D&0&BLUETOOTHDEVICE_{ADDR}"
HFP = rf"BTHENUM\{{0000111E-0000-1000-8000-00805F9B34FB}}_VID&00010000_PID&0000\7&1A2B3C4D&0&{ADDR}_C00000000"
MOUSE = r"BTHLE\DEV_112233445566\7&2B3C4D5E&0&112233445566"


def node(node_id, name="", battery=None, connected=None):
    return {"id": node_id, "name": name, "battery": battery, "connected": connected}


def monitor():
    m = bt.Monitor(demo=True)
    m.demo = False
    m.devices, m.state, m.readers = [], {}, {}
    m.settings["auto_bluetooth"] = True
    return m


class ClassicHeadset(unittest.TestCase):
    def test_level_on_hands_free_node(self):
        rows = [node(ROOT, "EDIFIER W820NB", None, True), node(HFP, "EDIFIER W820NB Hands-Free AG", 100)]
        self.assertEqual(b.parse(json.dumps(rows)), [{"id": "bt:" + HFP, "name": "EDIFIER W820NB", "kind": "headset",
                                                      "pct": 100, "connected": True}])

    def test_disconnected_state_comes_from_device_node(self):
        rows = [node(ROOT, "EDIFIER W820NB", None, False), node(HFP, "EDIFIER W820NB Hands-Free AG", 100)]
        self.assertFalse(b.merge(rows)[0]["connected"])

    def test_one_row_and_old_id_when_device_node_has_level(self):
        found = b.merge([node(HFP, "X Hands-Free AG", 70), node(ROOT, "X", 80, True)])
        self.assertEqual([(d["id"], d["pct"]) for d in found], [("bt:" + ROOT, 80)])

    def test_name_without_device_node(self):
        self.assertEqual(b.merge([node(HFP, "X Hands-Free AG", 70)])[0]["name"], "X")

    def test_bad_levels_and_other_devices(self):
        found = b.merge([node(ROOT, "X", 101, True), node(MOUSE, "MX Master 3", 55, True)])
        self.assertEqual([(d["name"], d["kind"], d["pct"]) for d in found], [("MX Master 3", "mouse", 55)])

    def test_address(self):
        self.assertEqual(b.address(ROOT), ADDR)
        self.assertEqual(b.address(HFP), ADDR)
        self.assertIsNone(b.address(r"BTH\MS_BTHBRB\7&1"))

    def test_property_types(self):
        self.assertEqual(b.decode_property(b.TYPE_BYTE, b"\x64"), 100)
        self.assertIs(b.decode_property(b.TYPE_BOOL, b"\xff"), True)
        self.assertIs(b.decode_property(b.TYPE_BOOL, b"\x00"), False)
        self.assertEqual(b.decode_property(b.TYPE_STRING, "耳机\0".encode("utf-16-le")), "耳机")
        self.assertIsNone(b.decode_property(0, b""))


class FreshlyConnected(unittest.TestCase):
    def test_new_device_shows_without_a_full_poll(self):
        m = monitor()
        off = b.merge([node(ROOT, "X", None, False), node(HFP, "X", 30)])
        on = b.merge([node(ROOT, "X", None, True), node(HFP, "X", 90)])
        with patch("core.bluetooth.quick_scan", side_effect=[off, on, on, None]):
            m.watch_bluetooth()
            st = m.state["bt:" + HFP]
            self.assertFalse(st["present"])
            self.assertTrue(m.watch_bluetooth())
            self.assertEqual((st["present"], st["pct"]), (True, 90))
            self.assertFalse(m.watch_bluetooth())      # 没变就不更新
            self.assertFalse(m.watch_bluetooth())      # cfgmgr32 用不了：留给普通的一轮读取

    def test_charged_while_away_is_not_charging(self):
        m = monitor()
        for connected, pct in ((True, 30), (False, 30), (True, 90)):
            m._apply_bluetooth(b.merge([node(ROOT, "X", pct, connected)]))
        self.assertFalse(m.state["bt:" + ROOT]["charging"])

    def test_refresh_forgets_cached_devices(self):
        m = monitor()
        m.hid_scan_count, m.logi = 4, {"C539": {"age": 3}}
        m.force_rescan()
        self.assertEqual((m.hid_scan_count, m.logi["C539"]["age"]), (0, 0))


class XboxPads(unittest.TestCase):
    def poll(self, key, level=None):
        m = monitor()
        rows = normalize([{"key": key, "name": "Xbox Wireless Controller", "via": "Xbox Wireless / Bluetooth",
                           "kind": "gamepad", "percent": 72, "level": level, "charging": False}])
        for row in rows:
            row["vid"] = row["pid"] = ""
        m.engine = type("E", (), {"poll": lambda self, mine: (rows, True)})()
        coarse = [{"id": "xinput:0:0", "name": "Xbox controller 1", "kind": "gamepad", "pct": 60}]
        with patch("core.xbox_xinput.scan", return_value=coarse):
            m._poll_engine()
            m._poll_xinput()
        return [(d["name"], m.state[d["id"]]["pct"]) for d in m.devices if m.state[d["id"]]["present"]]

    def test_real_percent_replaces_coarse_level(self):
        self.assertEqual(self.poll("xbox:0B13:0"), [("Xbox Wireless Controller", 72)])

    def test_coarse_rows_still_ignored(self):
        self.assertEqual(self.poll("xinput:0:0", "Medium"), [("Xbox controller 1", 60)])

    def test_bluetooth_pad_not_listed_twice(self):
        m = monitor()
        m._apply_bluetooth(b.merge([node(MOUSE, "Xbox Wireless Controller", 80, True)]))
        with patch("core.xbox_xinput.scan", return_value=[{"id": "xinput:0:0", "name": "Xbox controller 1",
                                                           "kind": "gamepad", "pct": 60}]):
            m._poll_xinput()
        self.assertEqual([d["name"] for d in m.devices], ["Xbox Wireless Controller"])


class FakeHid:
    """两个集合，只有 b"2" 会推送。"""
    reports = {}

    def open_path(self, path):
        self.queue = list(self.reports.get(path, []))

    def read(self, size, wait):
        return self.queue.pop(0) if self.queue else []

    def close(self):
        pass


class Rapoo(unittest.TestCase):
    def test_listens_to_every_vendor_collection(self):
        infos = [{"path": p, "usage_page": 0xFF00, "usage": 2} for p in (b"1", b"2")]
        with patch.object(rp, "hid", type("H", (), {"device": FakeHid})), \
                patch.object(FakeHid, "reports", {b"2": [[7, 0, 0, 0, 0, 0, 0, 1, 64]]}):
            dev = rp.RapooMouse("24AE", "1413", "Rapoo VT7", infos)
            self.assertEqual(dev.read(), (64, False))
            dev.close()
            self.assertEqual(dev.handles, {})

    def test_decode(self):
        self.assertEqual(rp.decode([7, 0, 0, 0, 0, 0, 0, 3, 64], False), (64, True, "receiver"))
        self.assertIsNone(rp.decode([7, 0, 0, 0, 0, 0, 0, 1, 0], False))                    # 还没量过
        linked = [7, 0, 0, 0, 0, 0, 0, 1, 64] + [0] * 9
        self.assertIsNone(rp.decode(linked + [0x00], False))                                  # 没有鼠标连着
        self.assertEqual(rp.decode(linked + [0x80], False), (64, False, "receiver"))

    def test_v2_models(self):
        self.assertEqual(rp.NAMES["1460"], "Rapoo VT7 V2")
        self.assertEqual(rp.NAMES["1413"], "Rapoo VT7")


class Version(unittest.TestCase):
    def test_version_and_changelog(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(bt.VERSION, "v1.06")
        log = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## v1.06 (", log)
        self.assertIn("## v1.06（", log)


if __name__ == "__main__":
    unittest.main()

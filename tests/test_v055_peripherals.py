"""v0.55："其他设备"里只列外设（按设备声明的 HID 用途分），其他的可以点"显示"看。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core.settings as cs  # noqa: E402
import settings_app as sa  # noqa: E402
from settings_app import is_peripheral  # noqa: E402


def hid(vid, pid, product, page, usage, maker="Maker", iface=0):
    return {"vendor_id": vid, "product_id": pid, "product_string": product, "manufacturer_string": maker,
            "usage_page": page, "usage": usage, "interface_number": iface}


class Classify(unittest.TestCase):
    def test_peripherals(self):
        self.assertTrue(is_peripheral({(0x01, 0x02), (0xFF00, 0x01)}, "Gaming Mouse"))       # 鼠标
        self.assertTrue(is_peripheral({(0x01, 0x06), (0x0C, 0x01)}, "Keyboard"))             # 键盘
        self.assertTrue(is_peripheral({(0x01, 0x05)}, "Controller"))                           # 手柄
        self.assertTrue(is_peripheral({(0x0B, 0x05), (0x0C, 0x01)}, "USB Audio"))             # 耳机接听键
        self.assertTrue(is_peripheral({(0x0C, 0x01), (0xFF13, 0x01)}, "Razer BlackShark V3 Pro"))   # 只有音量键的耳机接收器
        self.assertTrue(is_peripheral({(0xFF00, 0x01)}, "Wireless Receiver"))                 # 名字像接收器
        self.assertTrue(is_peripheral(set(), "Anything"))                                      # 没有用途信息：宁可多列

    def test_not_peripherals(self):
        self.assertFalse(is_peripheral({(0xFF72, 0x00A1)}, "AURA LED Controller"))           # 灯光控制器
        self.assertFalse(is_peripheral({(0x84, 0x04), (0x85, 0x01)}, "UPS"))                  # 电源
        self.assertFalse(is_peripheral({(0x20, 0x01)}, "Sensor Hub"))                         # 传感器
        self.assertFalse(is_peripheral({(0x0C, 0x01)}, "LG Monitor Controls"))                # 只有媒体键的显示器


class OthersList(unittest.TestCase):
    def test_flag_in_get_data(self):
        infos = [hid(0x3554, 0xF517, "Scyrox Turbo 8k dongle", 0x01, 0x02),
                 hid(0x0B05, 0x19AF, "AURA LED Controller", 0xFF72, 0xA1)]
        with tempfile.TemporaryDirectory() as d, patch.object(cs, "SETTINGS_FILE", Path(d) / "s.json"), \
                patch.object(sa, "_enumerate", lambda: infos), patch.object(sa, "read_state", lambda: {"devices": []}), \
                patch.object(sa, "load_devices", lambda: (None, [])):
            others = {o["vidpid"]: o["peripheral"] for o in sa.Api().get_data()["others"]}
        self.assertEqual(others, {"3554:F517": True, "0B05:19AF": False})


if __name__ == "__main__":
    unittest.main()

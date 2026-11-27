"""v0.37："其他设备"里同一个设备的几个接口合成一行；手动估算的类型按名字猜；芯片方案识别的名字不再带后缀。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import settings_app as sa  # noqa: E402
import core.settings as cs  # noqa: E402

XBOX = "Controller (Xbox One For Windows)"


def hid(vid, pid, product, maker="Microsoft"):
    return {"vendor_id": vid, "product_id": pid, "product_string": product, "manufacturer_string": maker}


class Others(unittest.TestCase):
    def others(self, infos, manual=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(cs, "SETTINGS_FILE", Path(tmp.name) / "s.json"), \
                patch.object(sa, "_enumerate", lambda: infos), \
                patch.object(sa, "read_state", lambda: {"devices": []}), \
                patch.object(sa, "load_devices", lambda: (None, [])), \
                patch.object(sa, "send_command", lambda c: None):
            api = sa.Api()
            if manual:
                api.manual_save(*manual)
            return api.get_data()["others"]

    def test_same_name_same_vid_merged(self):
        out = self.others([hid(0x045E, 0x02FF, XBOX), hid(0x045E, 0x0B02, XBOX)])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["vidpids"], ["045E:02FF", "045E:0B02"])
        self.assertEqual(out[0]["suggest_kind"], "gamepad")

    def test_different_names_or_vendors_not_merged(self):
        out = self.others([hid(0x045E, 0x02FF, XBOX), hid(0x045E, 0x0B02, "Something else"),
                           hid(0x1234, 0x0001, XBOX), hid(0x1234, 0x0002, ""), hid(0x1234, 0x0003, "")])
        self.assertEqual(len(out), 5)

    def test_estimate_on_one_interface_hides_whole_group(self):
        out = self.others([hid(0x045E, 0x02FF, XBOX), hid(0x045E, 0x0B02, XBOX)],
                          manual=("045E:02FF", "Xbox", "gamepad", 10, 100))
        self.assertEqual(out, [])

    def test_defaults_not_mutated(self):
        from core.settings import DEFAULTS
        self.others([hid(0x045E, 0x02FF, XBOX)], manual=("045E:02FF", "Xbox", "gamepad", 10, 100))
        self.assertEqual(DEFAULTS["manual"], {})

    def test_guess_kind(self):
        self.assertEqual(sa._guess_kind("Razer BlackShark V3 X Wireless Headset"), "headset")
        self.assertEqual(sa._guess_kind("ATK Z87 Keyboard Receiver"), "keyboard")
        self.assertEqual(sa._guess_kind("Scyrox Turbo 8k dongle"), "mouse")


class ChipName(unittest.TestCase):
    def test_no_suffix(self):
        src = (Path(__file__).resolve().parents[1] / "core" / "pulsar_family.py").read_text(encoding="utf-8")
        self.assertNotIn("（芯片方案识别）\"", src)


if __name__ == "__main__":
    unittest.main()

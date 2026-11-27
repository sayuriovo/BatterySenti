"""v0.57：官方网页驱动入口。只认得准的牌子，认不准不给按钮；网址只从表里取。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import web_drivers  # noqa: E402
from core.settings import DEFAULTS, clean  # noqa: E402


def key(vids, text, denied=False):
    m = web_drivers.match(vids, text, denied)
    return m and m["key"]


class Match(unittest.TestCase):
    def test_by_name(self):
        self.assertEqual(key(["373B"], "ATK VXE R1 SE+（接收器）"), "atk")
        self.assertEqual(key(["3554"], "VXE Dragonfly R1 Pro / Compx"), "atk")
        self.assertEqual(key(["3710"], "Pulsar 8K Dongle"), "pulsar")
        self.assertEqual(key([""], "MCHOSE A7 V3"), "mchose")
        self.assertEqual(key(["1234"], "ATTACK SHARK X3"), "attackshark")
        self.assertEqual(key(["1234"], "AttackShark R1"), "attackshark")

    def test_by_exclusive_vid(self):
        self.assertEqual(key(["24AE"], "2.4G Wireless Receiver"), "rapoo")
        self.assertEqual(key(["37B0"], "Wireless Receiver"), "lamzu")
        self.assertEqual(key(["36A7"], ""), "wlmouse")
        self.assertEqual(key(["3434"], "Wireless"), "keychron")

    def test_shared_chip_vid_alone_gives_nothing(self):
        # 3554 / 373B 下面有好几个牌子（还有 NOTHING 键盘），只有厂商 ID 时不能猜
        self.assertIsNone(key(["3554"], "USB Receiver"))
        self.assertIsNone(key(["373B"], "Compx 8k dongle-L"))
        self.assertIsNone(key(["3837"], "USB Receiver"))     # Realtek 方案共用

    def test_whole_word_only(self):
        self.assertIsNone(key(["1111"], "BATKING keyboard"))   # ATK 只是词的一部分
        self.assertIsNone(key(["1111"], "Pulsarix"))

    def test_corsair_only_listed_models_with_brand(self):
        self.assertEqual(key(["1B1C"], "CORSAIR / SABRE v2 PRO Wireless"), "corsair")
        self.assertIsNone(key(["1B1C"], "CORSAIR / HARPOON RGB"))           # 不在 Web Hub 支持列表
        self.assertIsNone(key(["1111"], "Vanguard Gamepad"))                # 有型号名、没有 CORSAIR

    def test_denied_never(self):
        self.assertIsNone(key(["373B"], "ATK keyboard", denied=True))

    def test_table_is_https_and_sourced(self):
        for d in web_drivers.DRIVERS:
            self.assertTrue(d["url"].startswith("https://"), d["key"])
            self.assertTrue(d.get("source"), d["key"])
            self.assertIn(d["kind"], ("web", "page"))

    def test_setting_default_off(self):
        self.assertIs(DEFAULTS["web_driver_links"], False)
        self.assertIs(clean({"web_driver_links": 1})["web_driver_links"], True)


class Open(unittest.TestCase):
    def test_unknown_key_not_opened(self):
        self.assertEqual(web_drivers.open_driver("https://evil.example"), {"ok": False})

    def test_firefox_default_uses_edge(self):
        opened = []
        with patch.object(web_drivers.sys, "platform", "win32"), \
                patch.object(web_drivers, "default_browser", lambda: "FirefoxURL-308046B0AF4A39CB"), \
                patch("os.startfile", opened.append, create=True):
            r = web_drivers.open_driver("atk")
        self.assertEqual(opened, ["microsoft-edge:https://hub.atk.pro/"])
        self.assertEqual(r["browser"], "edge")

    def test_chrome_default_kept(self):
        opened = []
        with patch.object(web_drivers.sys, "platform", "win32"), \
                patch.object(web_drivers, "default_browser", lambda: "ChromeHTML"), \
                patch("os.startfile", opened.append, create=True):
            r = web_drivers.open_driver("rapoo")
        self.assertEqual(opened, ["https://hub.rapoo.cn/home"])
        self.assertEqual(r["browser"], "default")


if __name__ == "__main__":
    unittest.main()


class GetData(unittest.TestCase):
    def run_get_data(self, enabled, state=()):
        import tempfile
        import core.settings as cs
        import settings_app as sa
        infos = [{"vendor_id": 0x5253, "product_id": 0x1020, "product_string": "MCHOSE A7 V3", "manufacturer_string": "MCHOSE",
                  "usage_page": 1, "usage": 2, "interface_number": 0},
                 {"vendor_id": 0x373B, "product_id": 0x12AE, "product_string": "ATK keyboard", "manufacturer_string": "x",
                  "usage_page": 1, "usage": 6, "interface_number": 0},
                 {"vendor_id": 0x24AE, "product_id": 0x1244, "product_string": "Receiver", "manufacturer_string": "",
                  "usage_page": 1, "usage": 2, "interface_number": 0}]
        with tempfile.TemporaryDirectory() as d, patch.object(cs, "SETTINGS_FILE", Path(d) / "s.json"):
            cs.save_settings(dict(cs.load_settings(), web_driver_links=enabled,
                                  names={"family:rapoo": "我的鼠标"}))
            with patch.object(sa, "_enumerate", lambda: infos), \
                    patch.object(sa, "read_state", lambda: {"devices": list(state)}), \
                    patch.object(sa, "load_devices", lambda: (None, [])):
                return sa.Api().get_data()

    def test_off_by_default_no_buttons(self):
        data = self.run_get_data(False)
        self.assertTrue(all(o["web_driver"] is None for o in data["others"]))

    def test_on(self):
        rapoo = {"id": "family:rapoo", "name": "Rapoo VT3 Pro Max", "source": "family", "vid": "24AE", "pid": "1244",
                 "present": True, "pct": 80}
        data = self.run_get_data(True, [rapoo])
        others = {o["vidpid"]: (o["web_driver"] or {}).get("key") for o in data["others"]}
        self.assertEqual(others["5253:1020"], "mchose")
        self.assertIsNone(others["373B:12AE"])        # 禁止列表里的 NOTHING 键盘，名字里有 ATK 也不给
        mine = {d["id"]: d for d in data["devices"]}
        self.assertEqual(mine["family:rapoo"]["name"], "我的鼠标")           # 改过名也照样认得出牌子
        self.assertEqual(mine["family:rapoo"]["web_driver"]["key"], "rapoo")


class V058(unittest.TestCase):
    def test_new_brands(self):
        self.assertEqual(key(["3057"], "USB Receiver"), "vaxee")
        self.assertEqual(key(["3554"], "Scyrox Turbo 8k dongle"), "scyrox")
        self.assertEqual(key(["33E4"], "Receiver"), "gwolves")
        self.assertEqual(key(["1234"], "Finalmouse ULX"), "finalmouse")

    def test_razer_only_web_models(self):
        self.assertEqual(key(["1532"], "Razer Viper V4 Pro"), "razer")
        self.assertEqual(key(["1532"], "Razer DeathAdder V4 Pro"), "razer")
        self.assertEqual(key(["1532"], "Razer Huntsman V3 Pro Mini"), "razer")
        self.assertIsNone(key(["1532"], "Razer Viper V3 Pro"))
        self.assertIsNone(key(["1532"], "Razer BlackShark V3 Pro"))

    def test_asus_only_listed_models_and_aura_denied(self):
        self.assertEqual(key(["0B05"], "ROG HARPE II ACE"), "asus")
        self.assertEqual(key(["0B05"], "ASUS ROG KERIS II ORIGIN"), "asus")
        self.assertIsNone(key(["0B05"], "ROG GLADIUS II"))
        self.assertIsNone(key(["0B05"], "AURA LED Controller", denied=True))


class V059(unittest.TestCase):
    def test_more_brands(self):
        cases = {"DAREU A950": "dareu", "达尔优 鼠标": "dareu", "AULA F99": "aula", "AJAZZ AJ199": "ajazz",
                 "Akko AG ONE": "akko", "Thunderobot ML903": "thunderobot", "MACHENIKE L8": "machenike",
                 "TAIDU 809": "taidu", "Redragon M916": "redragon", "Arbiter AKITSU": "arbiter",
                 "Ninjutso Sora V2": "ninjutso", "MADLIONS MAD60": "madlions", "FL ESPORTS VX5": "flesports",
                 "Fantech Helios": "fantech", "Hitscan Hyperlight": "hitscan", "Motospeed X7": "motospeed",
                 "Sprime PM1": "sprime"}
        for name, k in cases.items():
            self.assertEqual(key(["1234"], name), k, name)

    def test_steelseries_only_pro(self):
        self.assertEqual(key(["1038"], "SteelSeries Rival Pro Mini"), "steelseries")
        self.assertEqual(key(["1038"], "SteelSeries Sensei Pro"), "steelseries")
        self.assertIsNone(key(["1038"], "SteelSeries Rival 3 Wireless"))
        self.assertIsNone(key(["1038"], "SteelSeries Aerox 3"))

    def test_no_false_chinese_match(self):
        self.assertIsNone(key(["1532"], "雷蛇 毒蝰"))       # 雷蛇不是雷神

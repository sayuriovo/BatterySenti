"""雷柏（Rapoo）VT 系列游戏鼠标（VID 24AE）。电量是鼠标自己定时推送的，不需要发任何命令。

资料来源：雷柏官方网页驱动 Rapoo Hub（VT_nrf54L 解码器和硬件清单），HeyOkay/HaloBattery（MIT）providers/rapoo.py 的说明，
PyFlat/Device-Battery-Info（RapooProtocol.cs，旧固件的 BB B0 报告），zbndev/rapoo_battery（VT3 Pro Max），
以及 BatteryHub issue #136 用户抓包（VT1 Pro Max）。经 BatteryHub 驱动注释整理。代码是我们自己写的。
- 厂商集合 FF00:0002。新固件推送输入报告 07：[1] 低 4 位 = 连接方式（0 接收器 / 1 蓝牙 / 2 有线），
  [7] 状态（1 用电池、2 充电，0 无效），[8] 电量；15 字节以上时 [13..14] 是鼠标自己的 PID。
- 旧固件（VT3 Pro 1215/4415、VT1 Pro Max 1233/4433、VT3 Pro Max 1244）推送 7 字节 BB B0：[5] 状态、[6] 电量；
  充电时电量可能是 7F（未知）。
- 推送间隔几秒到十几秒，所以句柄一直开着，让 Windows 把两次读取之间收到的报告缓存起来。
"""

import time

from .hidutil import Device, enumerate_vid, hid
from .i18n import tr

VID = "24AE"
NAMES = {}
for _cable, _rx, _name in [("4610", "1410", "Rapoo VT0"), ("4620", "1420", "Rapoo VT0 Max"), ("4615", "1415", "Rapoo VT1"),
                           ("4644", "1444", "Rapoo VT1 Max"), ("4622", "1422", "Rapoo VT2"), ("4623", "1423", "Rapoo VT2 Max"),
                           ("4612", "1412", "Rapoo VT3"), ("4617", "1417", "Rapoo VT3 Max (Gen 2)"),
                           ("4B06", "1B06", "Rapoo VT3 Max V2"), ("4611", "1411", "Rapoo VT3S"), ("4621", "1421", "Rapoo VT3S Max"),
                           ("4613", "1413", "Rapoo VT7"), ("4616", "1416", "Rapoo VT7 Max"), ("4614", "1414", "Rapoo VT9 (Gen 2)"),
                           ("4618", "1418", "Rapoo VT9 Max"), ("4415", "1215", "Rapoo VT3 Pro"), ("4433", "1233", "Rapoo VT1 Pro Max")]:
    NAMES[_cable] = NAMES[_rx] = _name
NAMES["1244"] = "Rapoo VT3 Pro Max"
NAMES["14A9"] = "Rapoo VT9 Pro V2"      # HaloBattery providers/rapoo.py
MODELS = dict(NAMES)
LEGACY = {"1215", "4415", "1233", "4433", "1244"}


def decode(r, legacy):
    """→ (电量 或 None, 是否充电, 连接方式)；不是电量报告 → None。"""
    r = list(r or [])
    if not legacy and r[:1] == [0x07]:
        if len(r) < 9 or (r[1] & 0x0F) > 2:
            return None
        state, level, link = r[7], r[8], ("receiver", "bluetooth", "cable")[r[1] & 0x0F]
    elif legacy and r[:2] == [0xBB, 0xB0]:
        if len(r) < 7:
            return None
        state, level, link = r[5], r[6], None
    else:
        return None
    if state not in (1, 2):
        return None
    if level > 100:
        if legacy and state == 2 and level == 0x7F:
            return None, True, link
        return None
    return level, state == 2, link


class RapooMouse(Device):
    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.handle, self.path = None, None
        self.legacy = pid in LEGACY

    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF00 and i.get("usage") == 0x0002]

    def read(self):
        paths = self.candidate_paths()
        if not paths:
            return None, None
        if self.handle is None or self.path != paths[0]:
            self.close()
            try:
                self.handle = hid.device()
                self.handle.open_path(paths[0])
                self.path = paths[0]
            except Exception:
                self.handle = None
                return None, None
        latest = None
        try:
            for _ in range(64):                   # 先把缓存的报告读掉，取最新的一条
                r = self.handle.read(64, 30)
                if not r:
                    break
                latest = decode(r, self.legacy) or latest
            end = time.monotonic() + 5
            while latest is None and time.monotonic() < end:
                latest = decode(self.handle.read(64, 500), self.legacy)
        except Exception:
            self.close()
            return None, None
        if latest is None:
            return None, None
        level, charging, link = latest
        if link == "cable":
            charging = True
        return level, charging

    def close(self):
        if self.handle is not None:
            try:
                self.handle.close()
            except Exception:
                pass
        self.handle = None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if (VID, pid) in skip_vidpid:
            continue
        name = NAMES.get(pid) or next((i.get("product_string") for i in infos if i.get("product_string")), "") or tr("Rapoo 无线鼠标", "Rapoo wireless mouse")
        dev = RapooMouse(VID, pid, name, infos)
        if dev.candidate_paths():
            found.append(dev)
    return found

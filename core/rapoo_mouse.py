"""雷柏（Rapoo）VT 系列游戏鼠标（VID 24AE）。电量是鼠标自己定时推送的，不需要发任何命令。

资料来源：雷柏官方网页驱动 Rapoo Hub（VT_nrf54L 解码器和硬件清单），HeyOkay/HaloBattery（MIT）providers/rapoo.py 的说明，
PyFlat/Device-Battery-Info（RapooProtocol.cs，旧固件的 BB B0 报告），zbndev/rapoo_battery（VT3 Pro Max），
以及 BatteryHub issue #136 用户抓包（VT1 Pro Max）。经 BatteryHub 驱动注释整理。代码是我们自己写的。
- 厂商集合 FF00:0002。新固件推送输入报告 07：[1] 低 4 位 = 连接方式（0 接收器 / 1 蓝牙 / 2 有线），
  [7] 状态（1 用电池、2 充电，0 无效），[8] 电量；15 字节以上时 [13..14] 是鼠标自己的 PID。
- 旧固件（VT3 Pro 1215/4415、VT1 Pro Max 1233/4433、VT3 Pro Max 1244）推送 7 字节 BB B0：[5] 状态、[6] 电量；
  充电时电量可能是 7F（未知）。
- v1.06（HaloBattery RapooProvider.cs 和 qu1ncky/BatteryTray passive_mice.rs 的说明，都是 MIT）：状态 3 也是充电；
  电量 0 = 鼠标还没量过；接收器的 19 字节报告里 [18] 最高位为 0 = 没有鼠标连着；同一个接收器可能有两个 FF00:0002 集合，
  只有一个会推送，所以都要听；第二代 V2 型号的 PID。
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
# 型号 → 接收器和插线的 PID（v1.06）
for _name, _pids in {
    "VT0 Air Max": "14A1 46A1", "VT0 Max Master": "144A 464A", "VT1S Max V2": "1B0A 4B0A", "VT1S V2": "146A 466A",
    "VT2 Air Max V2": "1B12 4B12", "VT2 Max Master V2": "1475 4675", "VT2 Max V2": "1B09 4B09",
    "VT2 V2": "1468 4668", "VT2K Max": "14A4 46A4", "VT2S Air Max V2": "1B13 4B13",
    "VT2S Max Master V2": "1476 4676", "VT2S Max V2": "1B04 4B04", "VT2S V2": "145D 465D",
    "VT3 Air Max V2": "1B0C 4B0C", "VT3 Max Master V2": "146D 466D", "VT3 Pro V2": "14A5 46A5",
    "VT3 V2": "1462 4662", "VT3S Air Max": "14A2 46A2", "VT3S Air Max V2": "1B0D 4B0D",
    "VT3S Max Master": "144B 464B", "VT3S Max Master V2": "146E 466E", "VT3S Max V2": "1B07 4B07",
    "VT3S Pro V2": "14A6 46A6", "VT3S V2": "1464 4664", "VT4 Air Max V2": "1B14 4B14",
    "VT4 Max Master V2": "1477 4677", "VT4 Max V2": "1B03 4B03", "VT4 V2": "145B 465B", "VT6": "1451 4651",
    "VT6 Max": "1452 4652", "VT7 Air Max V2": "1B0E 4B0E", "VT7 Max Master V2": "1470 4670",
    "VT7 Max V2": "1B05 4B05", "VT7 Pro V2": "14A7 46A7", "VT7 V2": "1460 4660", "VT7S Air Max V2": "1B0F 4B0F",
    "VT7S Max Master V2": "1471 4671", "VT7S Max V2": "1B02 4B02", "VT7S Pro V2": "14A8 46A8",
    "VT7S V2": "1459 4659", "VT8 Air Max V2": "1B15 4B15", "VT8 Max Master V2": "1478 4678",
    "VT8 Max V2": "1B0B 4B0B", "VT8 V2": "146C 466C", "VT9 Air": "1200", "VT9 Air Max V2": "1B10 4B10",
    "VT9 Max Master V2": "1473 4673", "VT9 Max V2": "1B08 4B08", "VT9 Pro": "1205 185A 418A 4405",
    "VT9 Pro V2": "46A9", "VT9 V2": "1466 4666", "VT9S Air Max V2": "1B11 4B11", "VT9S Max Master V2": "1474 4674",
    "VT9S Max V2": "1B01 4B01", "VT9S Pro V2": "14AA 46AA", "VT9S V2": "1453 4653",
}.items():
    for _pid in _pids.split():
        NAMES[_pid] = f"Rapoo {_name}"
MODELS = dict(NAMES)
LEGACY = {"1215", "4415", "1233", "4433", "1244", "1200", "1205", "4405", "185A", "418A"}


def decode(r, legacy):
    """→ (电量 或 None, 是否充电, 连接方式)；不是电量报告 → None。"""
    r = list(r or [])
    if not legacy and r[:1] == [0x07]:
        if len(r) < 9 or (r[1] & 0x0F) > 2:
            return None
        if len(r) == 19 and r[1] & 0x0F == 0 and not r[18] & 0x80:
            return None                          # 接收器说没有鼠标连着，里面的电量不是现在的
        state, level, link = r[7], r[8], ("receiver", "bluetooth", "cable")[r[1] & 0x0F]
    elif legacy and r[:2] == [0xBB, 0xB0]:
        if len(r) < 7:
            return None
        state, level, link = r[5], r[6], None
    else:
        return None
    if state not in ((1, 2) if legacy else (1, 2, 3)):
        return None
    if level == 0 and not legacy:
        return None                              # 鼠标还没量过电量，不是没电
    if level > 100:
        if legacy and state == 2 and level == 0x7F:
            return None, True, link
        return None
    return level, state != 1, link


class RapooMouse(Device):
    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.handles = {}                         # 路径 → 一直开着的句柄
        self.legacy = pid in LEGACY

    def candidate_paths(self):
        return list(dict.fromkeys(i["path"] for i in self.infos
                                  if i.get("usage_page") == 0xFF00 and i.get("usage") == 0x0002))

    def _open(self):
        for path in self.candidate_paths():
            if path not in self.handles:
                handle = hid.device()
                try:
                    handle.open_path(path)
                except Exception:
                    continue
                self.handles[path] = handle

    def _next(self, path, wait):
        """读一条报告。这个集合出错（拔掉了）就关掉它，下次再打开。"""
        try:
            return self.handles[path].read(64, wait)
        except Exception:
            self._close(path)
            return None

    def read(self):
        self._open()
        latest = None
        for path in list(self.handles):           # 先把缓存的报告读掉，取最新的一条
            for _ in range(64):
                r = self._next(path, 30)
                if not r:
                    break
                latest = decode(r, self.legacy) or latest
        end = time.monotonic() + 5
        while latest is None and self.handles and time.monotonic() < end:
            for path in list(self.handles):
                latest = latest or decode(self._next(path, 250), self.legacy)
        if latest is None:
            return None, None
        level, charging, link = latest
        if link == "cable":
            charging = True
        return level, charging

    def _close(self, path):
        handle = self.handles.pop(path, None)
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    def close(self):
        for path in list(self.handles):
            self._close(path)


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

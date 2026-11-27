"""SteelSeries 无线鼠标电量。

协议来源：rivalcfg（flozz/rivalcfg，WTFPL 许可证）的设备配置 rivalcfg/devices/*.py
- Aerox 3/5/9 Wireless、Prime Wireless、Prime Mini Wireless：
  有线模式发 [0x92]，无线模式发 [0x92 | 0x40] = [0xD2]（Output 报告，Report ID 0，接口 3），读 2 字节；
  电量 = ((第 1 字节 & 0x7F) - 1) × 5，第 1 字节最高位 = 充电中
- Rival 3 Wireless、Rival 3 Wireless Gen 2（接口 3）、Rival 650 Wireless（接口 0）：
  发 [0xAA, 0x01]，读 3 字节；电量 = 第 0 字节，充电 = 第 2 字节非 0
只发这两种读电量命令。
"""

import time

from .hidutil import Device, enumerate_vid, pick

VID = "1038"
AEROX, RIVAL = "aerox", "rival"

# PID: (名称, 协议, 接口号, 是否无线模式)
MODELS = {
    "1842": ("SteelSeries Prime Wireless（有线）", AEROX, 3, False),
    "1840": ("SteelSeries Prime Wireless", AEROX, 3, True),
    "184A": ("SteelSeries Prime Mini Wireless（有线）", AEROX, 3, False),
    "1848": ("SteelSeries Prime Mini Wireless", AEROX, 3, True),
    "183A": ("SteelSeries Aerox 3 Wireless（有线）", AEROX, 3, False),
    "1838": ("SteelSeries Aerox 3 Wireless", AEROX, 3, True),
    "187A": ("SteelSeries Aerox 3 Wireless 龙狙版（有线）", AEROX, 3, False),
    "1878": ("SteelSeries Aerox 3 Wireless 龙狙版", AEROX, 3, True),
    "1854": ("SteelSeries Aerox 5 Wireless（有线）", AEROX, 3, False),
    "1852": ("SteelSeries Aerox 5 Wireless", AEROX, 3, True),
    "185E": ("SteelSeries Aerox 5 Wireless 命运2版（有线）", AEROX, 3, False),
    "185C": ("SteelSeries Aerox 5 Wireless 命运2版", AEROX, 3, True),
    "1862": ("SteelSeries Aerox 5 Wireless 暗黑4版（有线）", AEROX, 3, False),
    "1860": ("SteelSeries Aerox 5 Wireless 暗黑4版", AEROX, 3, True),
    "185A": ("SteelSeries Aerox 9 Wireless（有线）", AEROX, 3, False),
    "1858": ("SteelSeries Aerox 9 Wireless", AEROX, 3, True),
    "1876": ("SteelSeries Aerox 9 Wireless 魔兽版（有线）", AEROX, 3, False),
    "1874": ("SteelSeries Aerox 9 Wireless 魔兽版", AEROX, 3, True),
    "1830": ("SteelSeries Rival 3 Wireless", RIVAL, 3, True),
    "1872": ("SteelSeries Rival 3 Wireless Gen 2", RIVAL, 3, True),
    "172B": ("SteelSeries Rival 650 Wireless（有线）", RIVAL, 0, False),
    "1726": ("SteelSeries Rival 650 Wireless", RIVAL, 0, True),
}


def command(protocol, wireless):
    if protocol == AEROX:
        return [0x92 | (0x40 if wireless else 0)]
    return [0xAA, 0x01]


def parse(protocol, data):
    """返回 (电量, 是否充电) 或 None。"""
    if protocol == AEROX:
        if len(data) < 2:
            return None
        pct = ((data[1] & 0x7F) - 1) * 5
        charging = bool(data[1] & 0x80)
    else:
        if len(data) < 3:
            return None
        pct, charging = data[0], bool(data[2])
    if not 0 <= pct <= 100:  # rivalcfg 也这样丢弃超范围的值（比如鼠标关机时）
        return None
    return pct, charging


class SteelSeriesMouse(Device):
    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        _, self.protocol, self.interface, self.wireless = MODELS[pid]

    def candidate_paths(self):
        return pick(self.infos, interface=self.interface)

    def query(self, h):
        h.set_nonblocking(1)
        while h.read(64):
            pass
        if h.write([0x00] + command(self.protocol, self.wireless)) < 0:
            return None
        need = 2 if self.protocol == AEROX else 3
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            data = bytes(h.read(64))
            if len(data) >= need:
                got = parse(self.protocol, data)
                return got if got else (None, None)
            time.sleep(0.005)
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            found.append(SteelSeriesMouse(VID, pid, MODELS[pid][0], infos))
    return found

"""Rongyuan（融远）2.4G 接收器：Attack Shark、AJAZZ、MonsGeek、Akko 等很多鼠标和键盘都用它。

资料来源：qu1ncky/BatteryTray（MIT）RongyuanDongleProvider 里的接收器列表和协议，原本取自 ATTACK SHARK 官方网页驱动；
经 BatteryHub 驱动注释记录。代码是我们自己写的。
- 接口 2 的厂商集合 FFFF:0002。请求 Feature Report 0：00 F7 00 …（补零到集合的 Feature 长度）。
- 回复 Feature Report 0：[0] .. [1] 状态 [2] 键盘电量 [3] 鼠标电量 [4] 键盘不在线 [5] 鼠标不在线。
- 一个接收器可能同时连着键盘和鼠标，分别显示。回复里没有型号，名字取接收器的产品名去掉 "2.4G / 8K / Receiver" 这些词。
"""

import time

from .hidutil import Device, enumerate_vid

VID = None
MODELS = {}
RECEIVERS = {
    "0DB0": "197E 8E9A", "145F": "0376 038D", "14A5": "C045", "25AA": "2008 4008 4018",
    "3151": "4011 4014 4017 4021 4027 402D 4038 5006 5007 5008 5020 5026 502B 5031 5037 5038 503D 503F 5040 5042 "
            "5045 504B 504E 5050 5052 5055 505A",
    "342D": "E3E0 E3E1 E3E2 E3E6 E3E7 E3E8 E3F5 E3F6 E3F7 E3FB E3FC E3FD", "347A": "A302 A305",
    "374A": "A205 A217 A220 A223 A226 A229 A234 A237 A251 A263 A268 A311 A314 A319 A322 A329 A355",
    "379A": "1804 1807", "38A9": "0002", "38EE": "0000 0002 0039",
    "391D": "1A04 1A08 1A0E 1A13 1A25 1A2B 1A34 2017 2A05",
}
RECEIVERS = {(v, p) for v, pids in RECEIVERS.items() for p in pids.split()}
LINK_WORDS = {"2.4G", "2.4GHZ", "8K", "4K", "2K", "1K", "RECEIVER", "WIRELESS", "DONGLE", "USB"}


def vidpids():
    return set(RECEIVERS)


def brand(product):
    return " ".join(w for w in (product or "").split() if w.upper() not in LINK_WORDS)


def slot_name(vid, pid, product, keyboard):
    b = brand(product)
    if (vid, pid) == ("3151", "402D") and not keyboard and (not b or "ATTACK SHARK" in b.upper()):
        return "Attack Shark R3"
    if b:
        return f"{b} 无线{'键盘' if keyboard else '鼠标'}"
    return "无线键盘" if keyboard else "无线鼠标"


class RongyuanReceiver(Device):
    """一个接收器只显示一个设备：鼠标在线就显示鼠标，否则键盘在线就显示键盘（同时连着两个时只显示鼠标）。"""

    def __init__(self, vid, pid, name, infos, product):
        super().__init__(vid, pid, name, infos)
        self.product = product

    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFFFF and i.get("usage") == 0x0002
                and i.get("interface_number") == 2]

    def query(self, h):
        for attempt in range(3):
            if attempt:
                time.sleep(0.1)
            if h.send_feature_report(bytes([0x00, 0xF7]) + bytes(63)) < 0:
                return None
            time.sleep(0.02)
            r = list(h.get_feature_report(0, 65) or [])
            if len(r) < 7 or not any(r[2:7]):
                continue
            for keyboard, offline, level in ((False, r[5], r[3]), (True, r[4], r[2])):
                if offline:
                    continue
                self.kind = "keyboard" if keyboard else "mouse"
                self.name = slot_name(self.vid, self.pid, self.product, keyboard)
                return (level, None) if 1 <= level <= 100 else None
            return None, None              # 两个位置都没有设备在线
        return None


def discover(skip_vidpid):
    found = []
    for vid in sorted({v for v, _ in RECEIVERS}):
        for pid, infos in enumerate_vid(vid).items():
            if (vid, pid) not in RECEIVERS or (vid, pid) in skip_vidpid:
                continue
            product = next((i.get("product_string") for i in infos if i.get("product_string")), "")
            dev = RongyuanReceiver(vid, pid, slot_name(vid, pid, product, False), infos, product)
            if dev.candidate_paths():
                found.append(dev)
    return found

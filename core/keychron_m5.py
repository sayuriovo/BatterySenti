"""Keychron M5 鼠标插线时（3434:D048）的电量。

协议资料整理自 HeyOkay/HaloBattery（MIT）providers/keychron.py，原始来源是
csutcliff/keychron-battery-dkms（这个 Linux 驱动明确支持 3434:d048）。代码是我们自己写的。
- 接口 4 的厂商集合（那个驱动只按接口号找）。
- 请求：64 字节 feature report b3 06 00 …（Report ID 0xB3，命令 0x06 = 状态）。
- 回复：中断端点上的 64 字节 input report b4 06 …，第 20 字节是电量，≤100 才算数；没有充电标志。
- 最多 3 次，间隔 100 ms，每次等 500 ms。
Ultra-Link 8K 接收器（D028）由扩展引擎读，这里不碰。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "3434"
MODELS = {"D048": "Keychron M5"}


def request():
    buf = bytearray(64)
    buf[0], buf[1] = 0xB3, 0x06
    return buf


def parse(r):
    r = list(r or [])
    if len(r) <= 20 or r[0] != 0xB4 or r[1] != 0x06 or r[20] > 100:
        return None
    return r[20], None          # 回复里没有充电标志


class KeychronM5(Device):
    def candidate_paths(self):
        own = [i["path"] for i in self.infos if i.get("interface_number") == 4]
        return own or [i["path"] for i in self.infos if (i.get("usage_page") or 0) >= 0xFF00]

    def query(self, h):
        for attempt in range(3):
            if attempt:
                time.sleep(0.1)
            if h.send_feature_report(bytes(request())) < 0:
                continue
            got = parse(h.read(64, 500))
            if got:
                return got
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = KeychronM5(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

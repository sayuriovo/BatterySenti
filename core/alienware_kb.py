"""Alienware Pro Wireless Gaming Keyboard（2.4G 接收器 413C:211D）电量。

协议资料整理自 HeyOkay/HaloBattery（MIT）providers/alienware.py：来自 Alienware Command Center
的 USBPcap 抓包（其 issue #287），HaloBattery 已在真机上确认。代码是我们自己写的。
- 接收器只有一个厂商集合 FF00:0001（接口 1）。
- 请求：SET_REPORT feature，Report ID 0：00 | 0e a1 00 …（报告 64 字节，前面加 Report ID 共 65 字节）。
- 回复：同一集合上的 input report：0e a1 <电量> <状态> …；状态 04 = 充电中，00 = 用电池。
只读电量，不发别的。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "413C"
MODELS = {"211D": "Alienware Pro Wireless Gaming Keyboard"}


def request():
    buf = bytearray(65)
    buf[1], buf[2] = 0x0E, 0xA1
    return buf


def parse(r):
    r = list(r or [])
    if r[:1] == [0x00]:
        r = r[1:]
    if len(r) < 4 or r[0] != 0x0E or r[1] != 0xA1 or r[2] > 100:
        return None
    return r[2], r[3] == 0x04


class AlienwareKeyboard(Device):
    kind = "keyboard"

    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF00]

    def query(self, h):
        if h.send_feature_report(bytes(request())) < 0:
            return None
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            got = parse(h.read(65, 250))
            if got:
                return got
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = AlienwareKeyboard(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

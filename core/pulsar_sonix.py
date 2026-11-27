"""Pulsar 3710 厂商 ID 下不走 Compx 17 字节协议的鼠标：Sonix 方案的 X2 V3 / X2 V3 eS（以及共用接收器的 Xlite V4、X3），
和 Link 8K 接收器（3710:5501，JINGGG-X 等）。

资料来源：darthsoup/PulsarBattery（MIT）Sonix64Protocol.cs、CmouseDeviceCatalog.cs、Legacy17Protocol.cs，
bluesceada/pulsar-mouse-linux（xlite_v4_wireless.py，在 5402 + X3 上验证），经 BatteryHub 驱动注释整理；
Link 8K 的接口布局来自用户自己导出的描述符（v19.1）。代码是我们自己写的。
- Sonix（有线 3402 X2 V3、3406 X2 V3 eS；接收器 5402 1K、5403 8K）：厂商集合 FFFF:0001（接口 2、3，接口 2 不收 SET_FEATURE，
  所以先试编号大的）。Feature Report 0，64 字节包：[0]=00 [1]=类别 [2]=寄存器 [3]=子项 … [62..63]=前 62 字节的 16 位和（小端）。
  读电量 = 08 81 01；之后每 50 ms 读 Feature 0，直到回显这条命令：[0] 状态（01 已回答，02/05 等待），[6] 电量（FF = 没读数）。
  最后一直是 05 表示鼠标没连上。有线就是在充电；接收器回 0% 表示鼠标没连上。
- Link 8K（3710:5501）：接口 1 FF02:0002，输出报告 08 04 … 49（Compx 帧），回复 08 04 00 … [6] 电量 [7] 充电，
  17 字节之和 = 0x55；电量 0 且没充电表示读不到。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "3710"
SONIX = {"3402": ("Pulsar X2 V3", True), "3406": ("Pulsar X2 V3 eS", True),
         "5402": ("Pulsar 鼠标（1K 接收器）", False), "5403": ("Pulsar 鼠标（8K 接收器）", False)}
LINK8K = {"5501": "Pulsar 鼠标（Link 8K）"}
MODELS = {**{k: v[0] for k, v in SONIX.items()}, **LINK8K}


def sonix_request():
    p = bytearray(64)
    p[1], p[2], p[3] = 0x08, 0x81, 0x01
    total = sum(p[:62])
    p[62], p[63] = total & 0xFF, total >> 8
    return bytes([0]) + bytes(p)


class PulsarOther(Device):
    def candidate_paths(self):
        if self.pid in LINK8K:
            return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF02 and i.get("usage") == 0x0002
                    and i.get("interface_number") == 1]
        mine = [i for i in self.infos if i.get("usage_page") == 0xFFFF and i.get("usage") == 0x0001]
        mine.sort(key=lambda i: -(i.get("interface_number") or 0))
        return [i["path"] for i in mine]

    def query(self, h):
        return self.link8k(h) if self.pid in LINK8K else self.sonix(h)

    def sonix(self, h):
        wired = SONIX[self.pid][1]
        offline = False
        for _ in range(3):
            if h.send_feature_report(sonix_request()) < 0:
                return None
            for _ in range(6):
                time.sleep(0.05)
                r = list(h.get_feature_report(0, 65) or [])
                if len(r) < 8:
                    return None
                w = r[1:] if len(r) == 65 else r
                if w[1:4] != [0x08, 0x81, 0x01]:
                    continue
                if w[0] == 0x01:
                    if w[6] > 100:
                        return None
                    if w[6] == 0 and not wired:
                        return None, None
                    return w[6], True if wired else None
                offline = w[0] == 0x05
        return (None, None) if offline else None

    def link8k(self, h):
        h.write(bytes([0x08, 0x04] + [0] * 14 + [0x49]))
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            r = list(h.read(17, 100) or [])
            if len(r) < 17 or r[0] != 0x08 or r[1] != 0x04:
                continue
            if sum(r[:17]) & 0xFF != 0x55 or r[2] != 0 or r[6] > 100:
                continue
            if r[6] == 0 and r[7] == 0:
                return None, None
            return r[6], r[7] != 0
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = PulsarOther(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

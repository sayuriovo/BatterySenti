"""Sony DualShock 4 / DualSense / DualSense Edge 手柄电量。只读手柄自己不停发来的输入报告，不发任何东西。

协议来源：Linux 内核 drivers/hid/hid-playstation.c 和 hid-ids.h（GPL-2.0）
- DualSense：USB 报告 0x01（64 字节）状态字节在第 53 字节；蓝牙报告 0x31（78 字节）在第 54 字节。
  低 4 位 = 电量（0–10），高 4 位 = 充电状态（0 放电，1 充电，2 充满）。电量 = 低4位 × 10 + 5，最多 100。
- DualShock 4：USB 报告 0x01 状态字节在第 30 字节；蓝牙报告 0x11 在第 32 字节。
  低 4 位 = 电量，第 4 位 = 接着线。接线时 0–9 充电中、10 充电中 100%、11 充满；不接线时 0–10。
  无线接收器（0BA0）：状态字节后一个字节的第 2 位 = 1 表示没有手柄连着。
注意：蓝牙连接时，手柄可能只发简化报告（不带电量），这种情况下读不到电量。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "054C"
MODELS = {
    "05C4": ("DualShock 4", "ds4"), "09CC": ("DualShock 4（第二代）", "ds4"),
    "0BA0": ("DualShock 4 无线接收器", "ds4"),
    "0CE6": ("DualSense", "ds5"), "0DF2": ("DualSense Edge", "ds5"),
}


def parse(model, r, dongle=False):
    """r：一条输入报告（含 Report ID）。返回 (电量, 是否充电) / (None, None)（接收器没连手柄）/ None（不是完整报告）。"""
    if not r:
        return None
    if model == "ds5":
        offset = {0x01: 53, 0x31: 54}.get(r[0])
        if offset is None or len(r) <= offset or (r[0] == 0x01 and len(r) < 64):
            return None
        status = r[offset]
        level, state = status & 0x0F, status >> 4
        if state == 0x2:
            return 100, False
        if state in (0x0, 0x1):
            return min(level * 10 + 5, 100), state == 0x1
        return None
    offset = {0x01: 30, 0x11: 32}.get(r[0])
    if offset is None or len(r) <= offset + 1 or (r[0] == 0x01 and len(r) < 64):
        return None
    status, level = r[offset], r[offset] & 0x0F
    if dongle and r[offset + 1] & 0x04:  # 接收器上没有连着手柄
        return None, None
    if status & 0x10:  # 接着线
        if level <= 9:
            return level * 10 + 5, True
        if level == 10:
            return 100, True
        if level == 11:
            return 100, False
        return None
    return (min(level * 10 + 5, 100), False) if level <= 10 else None


class SonyPad(Device):
    kind = "gamepad"

    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.model = MODELS[pid][1]
        self.dongle = pid == "0BA0"

    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 1] or [i["path"] for i in self.infos]

    def query(self, h):
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            data = bytes(h.read(128, 100))
            got = parse(self.model, data, self.dongle)
            if got is not None:
                return got
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            found.append(SonyPad(VID, pid, MODELS[pid][0], infos))
    return found

"""Glorious Model O / O- / D / D- Wireless 电量。

协议来源：korkje/mxw（MIT 许可证）src/report/battery.rs、src/util/devices.rs
- VID 0x258A，接口 2
- 发 65 字节 feature report（含 Report ID 0）：第 3、4 字节 = 0x02，第 6 字节 = 0x83
- 等 50 毫秒后读 feature report：第 6 字节应为 0x83；第 1 字节是状态
  （0xA1 正常，0xA4 休眠，0xA3 唤醒中）；第 8 字节 = 电量百分比
只发这一条读电量命令。（Model O 2 等新款不在 mxw 的支持范围内，没有加。）
"""

import time

from .hidutil import Device, enumerate_vid, pick

VID = "258A"
MODELS = {
    "2011": "Glorious Model O Wireless（有线）", "2022": "Glorious Model O Wireless",
    "2013": "Glorious Model O- Wireless（有线）", "2024": "Glorious Model O- Wireless",
    "2012": "Glorious Model D Wireless（有线）", "2023": "Glorious Model D Wireless",
    "2014": "Glorious Model D- Wireless（有线）", "2025": "Glorious Model D- Wireless",
}
STATUS_OK, STATUS_ASLEEP = 0xA1, 0xA4


def request():
    buf = bytearray(65)
    buf[3], buf[4], buf[6] = 0x02, 0x02, 0x83
    return bytes(buf)


def parse(r):
    """r：读回的 65 字节（含 Report ID）。返回 (电量, 是否充电) / (None, None)（休眠）/ None（不是回复）。"""
    if len(r) < 9 or r[6] != 0x83:
        return None
    if r[1] == STATUS_ASLEEP:
        return None, None
    if r[1] != STATUS_OK:
        return None
    return max(1, min(100, r[8])), None


class GloriousMouse(Device):
    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.wired = "有线" in name

    def candidate_paths(self):
        return pick(self.infos, interface=2)

    def query(self, h):
        if h.send_feature_report(list(request())) < 0:
            return None
        time.sleep(0.05)
        got = parse(bytes(h.get_feature_report(0x00, 65)))
        if got and got[0] is not None and self.wired:
            got = (got[0], got[0] < 100)  # mxw：有线模式下显示为充电中
        return got


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            found.append(GloriousMouse(VID, pid, MODELS[pid], infos))
    return found

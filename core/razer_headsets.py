"""雷蛇无线耳机：BlackShark V2 Pro（2020 / 2023）、BlackShark V3 系列、Barracuda Pro / X。

这些耳机不用雷蛇鼠标那套 90 字节协议，每一代各有自己的厂商协议。协议资料整理自
HeyOkay/HaloBattery（MIT）docs/protocols.md 和 providers/blackshark*.py、barracuda.py 的说明，
它们的原始来源写在下面每一节。代码是我们自己写的。

1. "PA" 协议（BlackShark V2 Pro 2023 的接收器 0555/0556，Barracuda Pro 2.4 的 0583，Barracuda X 2022 的 0536）
   来源：OpenRazer PR #2862（从 Synapse 抓包解出）、HaloBattery #217/#256。
   厂商集合 FF00，64 字节输出报告，Report ID 0x02：
     查询：02 80 08 00 00 'P' 'A' 08 00 03 <命令> 00 …   命令 21 = 电量 0..100，2A = 充电（0 = 用电池）
     远程模式：02 80 07 00 00 'P' 'A' 0E 00 02 E1 <1 开 / 0 关>，Synapse 每次查询前后都发
     回复：02 … [12] = 命令回显、[13] = 01、[14] = 长度、[15] = 数据
   链路闲置约 0.3 秒会打盹，第一帧只用来唤醒，所以先多发一次"远程模式开"。查完一定发"远程模式关"。
2. Barracuda Pro（053A）：同一家族，但字段位置不同（HaloBattery 从 Synapse 抓包得出，#10 真机确认）：
     查询：01 80 08 'P' 'A' 08 08 03 <命令> …；远程模式：01 80 07 'P' 'A' 0E 08 02 E1 <1/0>
     回复：01 80 <长度> 'P' 'I' 08 … [13] = 命令回显、[14] = 01（回复）、[15] = 长度、[16] = 数据
3. BlackShark V2 Pro 2020（0528）：Feature Report 0xFF，64 字节，厂商集合 FF00。
   请求 FF 0A 00 FD 04 12 F1 02 05（OpenRazer issue #1280、Modzeleczek/RazerNariBatteryLevel）；
   回复以 FF 0F 05 FE 12 04 1F 08 05 开头：[11] 状态（01/02/03 用电池、09 充电、06 充满）、[12..13] 毫伏、
   [14] 电量（只有 100/80/50/30/10 这几档）。充电中耳机报的电量不可靠，所以充电时不显示数字。
   充电线（052E）不读，只读接收器。
4. BlackShark V3 系列（0576/0577 V3 Pro、0579/057A V3、0A4E/0A55 V3 Pro for Xbox）：FF14:0001 集合，
   Report ID 0x02，64 字节：[0]=02 [2]=60 [6]=4+参数个数 [9]=方向 [10]=类别 [12]=参数个数 [62]=0..61 的异或。
   电量：方向 80、类别 21 → 回复 [11]=01、[13]=电量；充电：类别 2A。0xFF = 链路还没好。
   来源：OpenRazer PR #2794 和 HaloBattery providers/blackshark_v3.py；我们自己的 0577 抓包也是这条命令。
   **频繁查询会让耳机断开无线连接**（OpenRazer 约 2 秒一次时出现），所以最多 5 分钟查一次。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "1532"
PA = {"0555": "Razer BlackShark V2 Pro (2023)", "0556": "Razer BlackShark V2 Pro (2023)",
      "0583": "Razer Barracuda Pro", "0536": "Razer Barracuda X (2022)"}
BARRACUDA_PRO = {"053A": "Razer Barracuda Pro"}
V2_2020 = {"0528": "Razer BlackShark V2 Pro (2020)"}
V3 = {"0576": "Razer BlackShark V3 Pro", "0577": "Razer BlackShark V3 Pro", "0579": "Razer BlackShark V3",
      "057A": "Razer BlackShark V3", "0A4E": "Razer BlackShark V3 Pro for Xbox",
      "0A55": "Razer BlackShark V3 Pro for Xbox"}
MODELS = {**PA, **BARRACUDA_PRO, **V2_2020, **V3}
V3_MIN_GAP = 300


def _wait(h, match, seconds=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = list(h.read(64, 50) or [])
        if r:
            got = match(r)
            if got is not None:
                return got
    return None


# ---------- 1. PA ----------
def pa_frame(cmd, kind=0x03, flag=0, remote=False):
    b = bytearray(64)
    b[0], b[1] = 0x02, 0x80
    b[2] = 0x07 if remote else 0x08
    b[5], b[6] = 0x50, 0x41
    b[7] = 0x0E if remote else 0x08
    b[9], b[10], b[11] = kind, cmd, flag
    return bytes(b)


def pa_reply(r, cmd):
    if len(r) >= 16 and r[0] == 0x02 and r[12] == cmd and r[13] == 0x01 and 1 <= r[14] <= len(r) - 15:
        return r[15]
    return None


def pa_query(h, cmd):
    remote_on = pa_frame(0xE1, kind=0x02, flag=1, remote=True)
    try:
        h.write(remote_on)               # 第一帧只用来唤醒链路
        time.sleep(0.035)
        for _ in range(3):
            h.write(remote_on)
            time.sleep(0.035)
            h.write(pa_frame(cmd))
            got = _wait(h, lambda r: pa_reply(r, cmd))
            if got is not None:
                return got
        return None
    finally:
        h.write(pa_frame(0xE1, kind=0x02, flag=0, remote=True))   # 无论如何都关掉远程模式
        time.sleep(0.035)


# ---------- 2. Barracuda Pro ----------
def bp_frame(cmd, remote=None):
    b = bytearray(64)
    b[0], b[1] = 0x01, 0x80
    b[3], b[4] = 0x50, 0x41
    if remote is None:
        b[2], b[5], b[6], b[7], b[8] = 0x08, 0x08, 0x08, 0x03, cmd
    else:
        b[2], b[5], b[6], b[7], b[8], b[9] = 0x07, 0x0E, 0x08, 0x02, 0xE1, 1 if remote else 0
    return bytes(b)


def bp_reply(r, cmd):
    if len(r) >= 17 and r[0] == 0x01 and r[3:5] == [0x50, 0x49] and r[13] == cmd and r[14] == 0x01 and r[15] >= 1:
        return r[16]
    return None


def bp_query(h, cmd):
    try:
        for _ in range(4):
            h.write(bp_frame(0, remote=True))
            time.sleep(0.035)
            h.write(bp_frame(cmd))
            got = _wait(h, lambda r: bp_reply(r, cmd))
            if got is not None:
                return got
        return None
    finally:
        h.write(bp_frame(0, remote=False))


# ---------- 3. BlackShark V2 Pro 2020 ----------
V2020_REQUEST = bytes([0xFF, 0x0A, 0x00, 0xFD, 0x04, 0x12, 0xF1, 0x02, 0x05]) + bytes(55)
V2020_PREFIX = [0xFF, 0x0F, 0x05, 0xFE, 0x12, 0x04, 0x1F, 0x08, 0x05]


def v2020_parse(r):
    """→ (电量 或 None, 是否充电 或 None)；不是回复返回 None。"""
    r = list(r or [])
    if len(r) < 15 or r[:9] != V2020_PREFIX or r[14] > 100:
        return None
    state = r[11]
    if state == 0x09:
        return None, True                 # 充电中：耳机报的电量不可靠，只显示在充电
    if state == 0x06:
        return r[14], True                # 充满
    if state in (0x01, 0x02, 0x03):
        return r[14], False
    return r[14], None


# ---------- 4. BlackShark V3 ----------
def v3_frame(direction, cls):
    b = bytearray(64)
    b[0], b[2], b[6], b[9], b[10] = 0x02, 0x60, 0x04, direction, cls
    x = 0
    for i in range(62):
        x ^= b[i]
    b[62] = x
    return bytes(b)


def v3_reply(r, cls):
    if len(r) >= 14 and r[0] == 0x02 and r[10] == cls and r[11] == 0x01 and r[13] != 0xFF:
        return r[13]
    return None


class RazerHeadset(Device):
    kind = "headset"

    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.last = None              # V3：(时间, 结果)
        self.woke = False

    def candidate_paths(self):
        if self.pid in V3:
            pages = (0xFF14,)
        else:
            pages = (0xFF00,)
        return [i["path"] for i in self.infos if i.get("usage_page") in pages]

    def read(self):
        if self.pid in V3 and self.last and time.monotonic() - self.last[0] < V3_MIN_GAP:
            return self.last[1]
        got = super().read()
        if self.pid in V3:
            self.last = (time.monotonic(), got)
        return got

    def query(self, h):
        if self.pid in PA:
            level = pa_query(h, 0x21)
            if level is None or level > 100:
                return None
            charging = pa_query(h, 0x2A)
            return level, None if charging is None else charging > 0
        if self.pid in BARRACUDA_PRO:
            level = bp_query(h, 0x21)
            if level is None or level > 100:
                return None
            charging = bp_query(h, 0x2A)
            return level, None if charging is None else charging > 0
        if self.pid in V2_2020:
            if h.send_feature_report(V2020_REQUEST) < 0:
                return None
            for _ in range(4):
                time.sleep(0.1)
                got = v2020_parse(h.get_feature_report(0xFF, 64))
                if got:
                    return got
            return None
        # V3：每次连接先发 Synapse 的三条唤醒帧，再查充电和电量
        if not self.woke:
            for direction, cls in ((0x00, 0x02), (0x00, 0x2A), (0x80, 0x2A)):
                h.write(v3_frame(direction, cls))
                time.sleep(0.03)
            self.woke = True
        h.write(v3_frame(0x80, 0x2A))
        charging = _wait(h, lambda r: v3_reply(r, 0x2A), 1.0)
        h.write(v3_frame(0x80, 0x21))
        level = _wait(h, lambda r: v3_reply(r, 0x21), 1.0)
        if level is None or level > 100:
            self.woke = False
            return None
        return level, None if charging is None else charging > 0


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = RazerHeadset(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

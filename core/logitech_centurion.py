"""Logitech G PRO X 2 LIGHTSPEED 耳机（接收器 046D:0AF7）电量。

这款耳机不走接收器上的 HID++（ff43），而是罗技的 "Centurion" 协议。协议资料整理自
HeyOkay/HaloBattery（MIT）providers/logitech_centurion.py 和 docs/protocols.md，
它们的原始来源是 pwr-Solaar/Solaar（logitech_receiver/base.py、device.py、centurion.py，
以及真机导出的 docs/devices/PRO X 2 LIGHTSPEED 0AF7.text）和 Sapd/HeadsetControl
（logitech_gpro_x2_lightspeed.hpp、protocols/logitech_centurion_protocol.hpp）。
HaloBattery 在真机上确认过（其 issue #103，读数和 G HUB 一致）。代码是我们自己写的。

- 通道：接口 3 的厂商集合 FFA0:0001，64 字节输出/输入报告，Report ID 0x51。
- 帧：51 <len> <flags> <载荷…>，len = 载荷长度 + 1。
- 直接问接收器：载荷 = <功能索引> <函数号|软件号 1> <参数>。回复回显前两个字节，数据从第 3 字节起；
  出错回复是 ff <功能索引> <函数号|软件号> <错误码>。
- 先在接收器上找功能：Root(索引 0) 函数 0 + 功能号 0x0001 → FeatureSet 的索引；
  FeatureSet 函数 0 → 功能个数；函数 0x10 <n> → 第 n 个功能的编号。找到 CenturionBridge(0x0003)。
- 通过桥问耳机：载荷 = <桥索引> 0x11 <长度高> <长度低> 00 <耳机功能索引> <函数号|1> <参数>。
  接收器先回确认（桥索引, 0x11），耳机的回答是（桥索引, 0x10），再 2 字节长度、00、功能索引
  （0xFF = 拒绝）、回显的函数字节、数据。
- 同样的方式在耳机上找功能，电量是 CenturionBatterySoc(0x0104) 函数 0：数据[0] = 百分比，
  数据[2] = 充电状态（0 放电、1 充电、2 USB 充电、3 充满）。
- 固件没有 0x0104 时，用 HeadsetControl 的固定请求 51 08 00 03 1a 00 03 00 04 0a：
  回复 51 0b …，第 8 字节 = 04 时第 10 字节是电量、第 12 字节 = 02 是充电；51 05 … 第 6 字节 = 00 表示耳机关着。
全部是读取（找功能、读电量），不发任何改设置的命令。PRO X 3（0B45）同样的读法在 HaloBattery 实测没有回应，不加。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "046D"
MODELS = {"0AF7": "Logitech G PRO X 2 LIGHTSPEED"}
PAGE, USAGE = 0xFFA0, 0x0001
REPORT = 0x51
SIZE = 64
SW = 0x01
F_ROOT, F_SET, F_BRIDGE, F_BATTERY = 0x0000, 0x0001, 0x0003, 0x0104
LEGACY = [0x51, 0x08, 0x00, 0x03, 0x1A, 0x00, 0x03, 0x00, 0x04, 0x0A]
WAIT = 1.5


class HeadsetOff(Exception):
    pass


def build(payload):
    out = bytearray(SIZE)
    out[0], out[1] = REPORT, len(payload) + 1
    out[3:3 + len(payload)] = bytes(payload[:SIZE - 3])
    return out


def unpack(r):
    """收到的帧 → 载荷；不是 0x51 帧或长度不对时返回 None。"""
    if not r or len(r) < 4 or r[0] != REPORT or r[1] <= 1 or r[1] + 2 > len(r):
        return None
    return list(r[3:2 + r[1]])


def battery_from(data):
    if not data or data[0] > 100:
        return None
    return data[0], len(data) >= 3 and data[2] in (1, 2, 3)


def battery_from_legacy(r):
    if len(r) >= 13 and r[0] == REPORT and r[1] == 0x0B and r[8] == 0x04 and r[10] <= 100:
        return r[10], r[12] == 0x02
    return None


class Session:
    """一次打开的接收器。h 是 hidapi 设备（测试时换成假的）。"""

    def __init__(self, h, clock=time.monotonic):
        self.h, self.clock = h, clock

    def frames(self):
        end = self.clock() + WAIT
        while self.clock() < end:
            r = list(self.h.read(SIZE, 100) or [])
            if r:
                yield r

    def receiver(self, index, function, params=()):
        fn = (function & 0xF0) | SW
        self.h.write(bytes(build([index, fn, *params])))
        for r in self.frames():
            p = unpack(r)
            if not p or len(p) < 2:
                continue
            if p[0] == 0xFF and len(p) >= 3 and p[1] == index and p[2] == fn:
                raise ValueError(f"接收器拒绝了功能 {index:#04x}")
            if p[0] == index and p[1] == fn:
                return p[2:]
        raise TimeoutError("接收器没有回复")

    def headset(self, bridge, index, function, params=()):
        fn = (function & 0xF0) | SW
        sub = [0x00, index, fn, *params]
        self.h.write(bytes(build([bridge, 0x10 | SW, (len(sub) >> 8) & 0x0F, len(sub) & 0xFF, *sub])))
        acked = False
        for r in self.frames():
            p = unpack(r)
            if not p or len(p) < 2 or p[0] != bridge or (p[1] >> 4) != 0x1:
                continue
            if (p[1] & 0x0F) == SW:
                acked = True            # 接收器收下了，等耳机回答
                continue
            if (p[1] & 0x0F) != 0 or len(p) < 7 or p[4] != 0x00:
                continue
            if p[5] == 0xFF and p[6] == index:
                raise ValueError(f"耳机拒绝了功能 {index:#04x}")
            if p[5] == index and p[6] == fn:
                return p[7:]
        if acked:
            raise HeadsetOff("接收器确认了，耳机没回答（关机或不在范围内）")
        raise TimeoutError("接收器没有确认")

    def discover(self):
        ident = [F_SET >> 8, F_SET & 0xFF]
        fs = self.receiver(F_ROOT, 0x00, ident)
        if not fs or fs[0] == 0:
            raise ValueError("接收器没有 FeatureSet")
        bridge = None
        for n in range(self.receiver(fs[0], 0x00)[0]):
            d = self.receiver(fs[0], 0x10, [n])
            if len(d) >= 3 and (d[1] << 8 | d[2]) == F_BRIDGE:
                bridge = n
                break
        if bridge is None:
            raise ValueError("接收器上没有 Centurion 桥")
        hs = self.headset(bridge, F_ROOT, 0x00, ident)
        if not hs or hs[0] == 0:
            raise ValueError("耳机没有 FeatureSet")
        features = {}
        for n in range(self.headset(bridge, hs[0], 0x00)[0]):
            d = self.headset(bridge, hs[0], 0x10, [n])
            if len(d) >= 3:
                features[d[1] << 8 | d[2]] = n
        return bridge, features

    def legacy(self):
        self.h.write(bytes(LEGACY + [0] * (SIZE - len(LEGACY))))
        seen = 0
        for r in self.frames():
            if r[0] != REPORT:
                continue
            seen += 1
            if len(r) >= 7 and r[1] == 0x05 and r[6] == 0x00:
                raise HeadsetOff("耳机关着")
            got = battery_from_legacy(r)
            if got or seen >= 4:
                return got
        return None


class CenturionHeadset(Device):
    kind = "headset"

    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.known = None        # (桥索引, 耳机功能表)，找过一次就记住

    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == PAGE and i.get("usage") == USAGE]

    def query(self, h):
        s = Session(h)
        try:
            if self.known is None:
                self.known = s.discover()
            bridge, features = self.known
            index = features.get(F_BATTERY)
            got = s.legacy() if index is None else battery_from(s.headset(bridge, index, 0x00))
        except HeadsetOff:
            return None, None
        except (TimeoutError, ValueError, IndexError):
            self.known = None                   # 下次重新找功能
            raise
        return got if got else None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = CenturionHeadset(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

"""Logitech 接收器（Unifying / Bolt / Lightspeed / Nano）上的设备电量，用 HID++ 2.0 协议读取。

协议资料来源（只参考协议事实，代码自己写）：
- 接收器 PID 列表：Solaar（pwr-Solaar/Solaar，lib/logitech_receiver/base_usb.py）
- 报文格式、功能号、电量回复的含义：Linux 内核 drivers/hid/hid-logitech-hidpp.c
- 思路：krisgfx9/Wireless-Device-Battery-Monitor 也是这样按 HID++ 协议族支持 Logitech

只发读取类请求：
- 根功能 getFeature（查某个功能在设备上的编号）
- 设备名称/类型（0x0005）的 getCount / getDeviceName / getType
- 电量功能的读取：0x1004 getCapabilities / getStatus，0x1000 getLevelStatus，0x1001 getVoltage
"""

import logging
import time

from .config import is_denied
from .i18n import tr

log = logging.getLogger("battery")

try:
    import hid
except ImportError:
    hid = None

VID = "046D"
RECEIVERS = {  # 来自 Solaar 的接收器列表
    "C548": "Bolt",
    "C52B": "Unifying", "C532": "Unifying",
    "C518": "Nano", "C51A": "Nano", "C51B": "Nano", "C521": "Nano", "C525": "Nano", "C526": "Nano",
    "C52E": "Nano", "C52F": "Nano", "C531": "Nano", "C534": "Nano", "C535": "Nano", "C537": "Nano",
    "6042": "Nano",
    "C539": "Lightspeed", "C53A": "Lightspeed", "C53D": "Lightspeed", "C53F": "Lightspeed",
    "C541": "Lightspeed", "C545": "Lightspeed", "C547": "Lightspeed", "C54D": "Lightspeed",
}

SHORT, LONG = 0x10, 0x11
SWID = 0x0B  # 自己的"软件编号"，用来认出哪些回复是给我们的（避开 Logitech 软件常用的编号）
F_ROOT, F_NAME = 0x0000, 0x0005
F_UNIFIED, F_LEVEL, F_VOLTAGE = 0x1004, 0x1000, 0x1001
DEVICE_TYPES = {0: "keyboard", 3: "mouse", 4: "mouse", 5: "mouse", 8: "headset", 11: "gamepad", 12: "gamepad"}

# 锂电池电压 → 电量的粗略对照（自己按单节锂电池常见放电曲线整理的近似值，只用于只报电压的设备）
VOLTAGE_CURVE = [(4150, 100), (4100, 95), (4000, 85), (3900, 72), (3800, 55), (3750, 45),
                 (3700, 33), (3650, 20), (3600, 12), (3500, 5), (3400, 0)]


def voltage_to_percent(mv):
    if mv >= VOLTAGE_CURVE[0][0]:
        return 100
    for (v1, p1), (v2, p2) in zip(VOLTAGE_CURVE, VOLTAGE_CURVE[1:]):
        if mv >= v2:
            return round(p2 + (p1 - p2) * (mv - v2) / (v1 - v2))
    return 0


class Receiver:
    """一个插着的 Logitech 接收器。打开它的 HID++ 集合，查询上面配对的设备。"""

    def __init__(self, pid, infos):
        self.pid = pid
        self.kind = RECEIVERS[pid]
        self.handles = []
        self.writer = None
        errors = []
        for info in infos:
            if info.get("usage_page") != 0xFF00:
                continue  # HID++ 只在厂商自定义集合（0xFF00）上
            h = hid.device()
            try:
                h.open_path(info["path"])
                h.set_nonblocking(1)
            except Exception as e:
                errors.append(str(e) or type(e).__name__)
                continue
            self.handles.append(h)
            if info.get("usage") == 0x0002:  # 长报文集合
                self.writer = h
        if self.writer is None and self.handles:
            self.writer = self.handles[-1]
        if not self.handles:
            log.warning("Logitech 接收器 046D:%s 的 HID++ 集合打不开：%s", pid,
                        "；".join(sorted(set(errors))) or "没有找到 0xFF00 集合")

    def close(self):
        for h in self.handles:
            try:
                h.close()
            except Exception:
                pass
        self.handles = []

    def request(self, dev, feature_index, function, params=b"", timeout=0.4):
        """发一条长报文请求，等对应的回复。返回参数部分（bytes），出错或超时返回 None。"""
        if not self.writer:
            return None
        head = (function << 4) | SWID
        msg = bytes([LONG, dev, feature_index, head]) + bytes(params)
        msg = msg + bytes(20 - len(msg))
        for h in self.handles:  # 清掉积压的报文
            while h.read(64):
                pass
        if self.writer.write(list(msg)) < 0:
            return None
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for h in self.handles:
                r = bytes(h.read(64))
                if len(r) < 6 or r[1] != dev:
                    continue
                if r[0] == LONG and r[2] == feature_index and r[3] == head:
                    return r[4:]
                if r[0] == LONG and r[2] == 0xFF and r[3] == feature_index and r[4] == head:
                    return None  # HID++ 2.0 错误
                if r[0] == SHORT and r[2] == 0x8F and r[3] == feature_index and r[4] == head:
                    return None  # HID++ 1.0 错误（比如这个位置没有设备、设备不在线）
            time.sleep(0.005)
        return None

    def feature(self, dev, feature_id):
        r = self.request(dev, 0x00, 0, bytes([feature_id >> 8, feature_id & 0xFF]))
        return r[0] if r and r[0] else None

    def device_name(self, dev, idx):
        r = self.request(dev, idx, 0)
        if not r:
            return None
        length, name = r[0], b""
        while len(name) < length:
            chunk = self.request(dev, idx, 1, bytes([len(name)]))
            if not chunk:
                break
            name += chunk[:length - len(name)]
        return name.decode("utf-8", "replace").strip("\x00 ") or None

    def discover(self):
        """找出接收器上在线的设备。返回 [{index, name, kind, battery:(功能号, 功能索引)}]。"""
        found = []
        for dev in range(1, 7):
            name_idx = self.feature(dev, F_NAME)
            battery = None
            for fid in (F_UNIFIED, F_LEVEL, F_VOLTAGE):
                idx = self.feature(dev, fid)
                if idx:
                    battery = (fid, idx)
                    break
            if battery is None:
                continue  # 没有设备、设备不在线，或者不支持 HID++ 2.0 电量
            name = self.device_name(dev, name_idx) if name_idx else None
            kind = "mouse"
            if name_idx:
                t = self.request(dev, name_idx, 2)
                if t:
                    kind = DEVICE_TYPES.get(t[0], "device")
            soc_ok = True
            if battery[0] == F_UNIFIED:
                caps = self.request(dev, battery[1], 0)
                soc_ok = bool(caps and caps[1] & 0x02)
            found.append({"index": dev, "name": name or tr(f"Logitech 设备 {dev}", f"Logitech device {dev}"), "kind": kind,
                          "battery": battery, "soc": soc_ok})
        return found

    def read(self, d):
        """返回 (电量百分比, 是否充电)，读不到返回 (None, None)。"""
        fid, idx = d["battery"]
        if fid == F_UNIFIED:
            r = self.request(d["index"], idx, 1)
            if not r:
                return None, None
            charging = r[2] in (1, 2)
            if r[2] == 3:
                return 100, False
            if d["soc"]:
                return r[0], charging
            level = r[1]  # 不支持百分比的设备：只有"满/好/低/严重"四档
            pct = 100 if level & 8 else 60 if level & 4 else 20 if level & 2 else 5 if level & 1 else None
            return pct, charging
        if fid == F_LEVEL:
            r = self.request(d["index"], idx, 0)
            if not r:
                return None, None
            if r[2] == 3:
                return 100, False
            return r[0], r[2] in (1, 2, 4)
        r = self.request(d["index"], idx, 0)  # F_VOLTAGE
        if not r:
            return None, None
        mv, flags = (r[0] << 8) | r[1], r[2]
        charging = bool(flags & 0x80) and (flags & 0x07) == 0
        if flags & 0x80 and (flags & 0x07) == 1:
            return 100, False
        return voltage_to_percent(mv), charging


def present_receivers():
    """插着的 Logitech 接收器：{pid: [hid 集合信息...]}。只枚举。"""
    if hid is None:
        return {}
    out = {}
    for info in hid.enumerate(int(VID, 16), 0):
        pid = f"{info['product_id']:04X}"
        if pid in RECEIVERS and not is_denied(VID, pid):
            out.setdefault(pid, []).append(info)
    return out

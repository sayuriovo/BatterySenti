"""Razer 无线鼠标和无线键盘电量（OpenRazer 资料里明确支持读电量的型号）。

协议资料来源（只参考协议事实，代码自己写）：openrazer/openrazer
- driver/razercommon.h：90 字节报告结构、状态码
- driver/razercommon.c：校验 = 第 2–87 字节异或
- driver/razerchromacommon.c：读电量 命令类 0x07 / 命令号 0x80，读充电状态 0x07 / 0x84，数据长度 0x02
- driver/razermouse_driver.c / .h：哪些鼠标支持、每个型号用的 transaction id、哪些型号用接口 3
- driver/razerkbd_driver.c / .h：哪些键盘支持、transaction id（0x1F / 0x9F / 0x3F）、接口号（2 或 3）
- driver/razermouse_driver.c 的 razer_get_report：每个型号发命令后等多久再读回复
另外用 xzeldon/razer-battery-report（MIT，专门在 Windows 上读雷蛇电量）的型号表做了交叉核对：
两边共有的 70 个型号，transaction id、接口号、能否读充电全部一致；Basilisk V4 Pro 只有它有，按它加入。
- 电量在回复的 arguments[1]，范围 0–255

只发这两条读取命令，只发给下面表里列出的型号。
（注意：Razer 耳机，比如 BlackShark V3 Pro，用的是另一套协议，在 devices.json 里单独配置。）
"""

import logging
import time

from .config import is_denied

log = logging.getLogger("battery")

try:
    import hid
except ImportError:
    hid = None

VID = "1532"
STATUS_BUSY, STATUS_OK = 0x01, 0x02

# PID: (名称, transaction id, 接口号, 能否读充电状态)。来自 OpenRazer 的型号表。
MODELS = {
    "0059": ("Razer Lancehead（有线）", 0x3F, 0, True), "005A": ("Razer Lancehead（无线）", 0x3F, 0, True),
    "0072": ("Razer Mamba Wireless（接收器）", 0x3F, 0, True), "0073": ("Razer Mamba Wireless（有线）", 0x3F, 0, True),
    "007C": ("Razer DeathAdder V2 Pro（有线）", 0x3F, 0, True), "007D": ("Razer DeathAdder V2 Pro（无线）", 0x3F, 0, True),
    "008F": ("Razer Naga Pro（有线）", 0x1F, 0, True), "0090": ("Razer Naga Pro（无线）", 0x1F, 0, True),
    "0088": ("Razer Basilisk Ultimate（接收器）", 0x1F, 0, True), "0086": ("Razer Basilisk Ultimate（有线）", 0x1F, 0, True),
    "006F": ("Razer Lancehead Wireless（接收器）", 0x1F, 0, True), "0070": ("Razer Lancehead Wireless（有线）", 0x1F, 0, True),
    "0062": ("Razer Atheris（接收器）", 0x1F, 0, False),
    "0094": ("Razer Orochi V2（接收器）", 0x1F, 0, False), "0095": ("Razer Orochi V2（蓝牙）", 0x1F, 0, False),
    "0077": ("Razer Pro Click（接收器）", 0x1F, 0, True), "0080": ("Razer Pro Click（有线）", 0x1F, 0, True),
    "009C": ("Razer DeathAdder V2 X HyperSpeed", 0x1F, 0, False),
    "00A6": ("Razer Viper V2 Pro（无线）", 0x1F, 0, True), "00A5": ("Razer Viper V2 Pro（有线）", 0x1F, 0, True),
    "009E": ("Razer Viper Mini SE（有线）", 0x1F, 0, True), "009F": ("Razer Viper Mini SE（无线）", 0x1F, 0, True),
    "00B0": ("Razer Cobra Pro（无线）", 0x1F, 0, True), "00AF": ("Razer Cobra Pro（有线）", 0x1F, 0, True),
    "00B7": ("Razer DeathAdder V3 Pro（无线）", 0x1F, 0, True), "00B6": ("Razer DeathAdder V3 Pro（有线）", 0x1F, 0, True),
    "00C3": ("Razer DeathAdder V3 Pro（无线）", 0x1F, 0, True), "00C2": ("Razer DeathAdder V3 Pro（有线）", 0x1F, 0, True),
    "00C4": ("Razer DeathAdder V3 HyperSpeed（有线）", 0x1F, 0, True),
    "00C5": ("Razer DeathAdder V3 HyperSpeed（无线）", 0x1F, 0, True),
    "00B3": ("Razer HyperPolling 无线接收器", 0x1F, 0, True),
    "00AA": ("Razer Basilisk V3 Pro（有线）", 0x1F, 0, True), "00AB": ("Razer Basilisk V3 Pro（无线）", 0x1F, 0, True),
    "00CB": ("Razer Basilisk V3 35K", 0x1F, 3, True),
    "00CC": ("Razer Basilisk V3 Pro 35K（有线）", 0x1F, 0, True),
    "00CD": ("Razer Basilisk V3 Pro 35K（无线）", 0x1F, 0, True),
    "00D6": ("Razer Basilisk V3 Pro 35K 幻影绿（有线）", 0x1F, 0, True),
    "00D7": ("Razer Basilisk V3 Pro 35K 幻影绿（无线）", 0x1F, 0, True),
    "009A": ("Razer Pro Click Mini（接收器）", 0x1F, 0, True),
    "00A7": ("Razer Naga V2 Pro（有线）", 0x1F, 0, True), "00A8": ("Razer Naga V2 Pro（无线）", 0x1F, 0, True),
    "00B4": ("Razer Naga V2 HyperSpeed（接收器）", 0x1F, 0, False),
    "00B8": ("Razer Viper V3 HyperSpeed", 0x1F, 0, False),
    "00B9": ("Razer Basilisk V3 X HyperSpeed", 0x1F, 0, False),
    "00D4": ("Razer Basilisk Mobile（接收器）", 0x1F, 0, False), "00D3": ("Razer Basilisk Mobile（有线）", 0x1F, 0, False),
    "00BE": ("Razer DeathAdder V4 Pro（有线）", 0x1F, 0, True), "00BF": ("Razer DeathAdder V4 Pro（无线）", 0x1F, 0, True),
    "00C0": ("Razer Viper V3 Pro（有线）", 0x1F, 0, True), "00C1": ("Razer Viper V3 Pro（无线）", 0x1F, 0, True),
    "00C8": ("Razer Pro Click V2 Vertical（无线）", 0x1F, 0, True),
    "00C7": ("Razer Pro Click V2 Vertical（有线）", 0x1F, 0, True),
    "00D0": ("Razer Pro Click V2（有线）", 0x1F, 0, True), "00D1": ("Razer Pro Click V2（无线）", 0x1F, 0, True),
    "001F": ("Razer Naga Epic", 0xFF, 0, True),
    "0024": ("Razer Mamba 2012（有线）", 0xFF, 0, True), "0025": ("Razer Mamba 2012（无线）", 0xFF, 0, True),
    "0032": ("Razer Ouroboros", 0xFF, 0, True),
    "003E": ("Razer Naga Epic Chroma", 0xFF, 0, True), "003F": ("Razer Naga Epic Chroma（底座）", 0xFF, 0, True),
    "0044": ("Razer Mamba（有线）", 0xFF, 0, True), "0045": ("Razer Mamba（无线）", 0xFF, 0, True),
    "007A": ("Razer Viper Ultimate（有线）", 0xFF, 0, True), "007B": ("Razer Viper Ultimate（无线）", 0xFF, 0, True),
    "0083": ("Razer Basilisk X HyperSpeed", 0xFF, 0, False),
    # 下面这几款第一次整理时漏了（网页读取工具把头文件截断了），2026-11-19 从源码补上
    "00DA": ("Razer Cobra HyperSpeed（有线）", 0x1F, 0, True),
    "00DB": ("Razer Cobra HyperSpeed（无线）", 0x1F, 0, True),
    "00DE": ("Razer Viper V3 Pro SE（有线）", 0x1F, 0, True),
    "00DF": ("Razer Viper V3 Pro SE（无线）", 0x1F, 0, True),
    "00E0": ("Razer Orochi V2 2026（接收器）", 0x1F, 0, False),
    "00E5": ("Razer Viper V4 Pro（有线）", 0x1F, 3, True),
    "00E6": ("Razer Viper V4 Pro（无线）", 0x1F, 3, True),
    # OpenRazer 还没有，来自 xzeldon/razer-battery-report（MIT，Windows 工具）的型号表
    "00E2": ("Razer Basilisk V4 Pro（有线）", 0x1F, 3, True),
    "00E3": ("Razer Basilisk V4 Pro（无线）", 0x1F, 3, True),
}

# 每个型号发命令后要等多久再读回复（毫秒），来自 OpenRazer razermouse_driver.c 的 razer_get_report：
# 新款接收器 31 ms，Atheris / Orochi 接收器 400 ms，Viper 系接收器 59.9 ms，其他 0.6 ms
WAIT_MS = {"00E2": 59.9, "00E3": 59.9, "006F": 31, "0070": 31, "0072": 31, "0073": 31, "0083": 31, "0088": 31, "0086": 31, "0077": 31, "0080": 31, "0090": 31, "009C": 31, "00A6": 31, "00A5": 31, "00DB": 31, "00DA": 31, "00B0": 31, "00AF": 31, "00B7": 31, "00B6": 31, "00C3": 31, "00C2": 31, "00C4": 31, "00C5": 31, "00AA": 31, "00AB": 31, "00CC": 31, "00CD": 31, "00D6": 31, "00D7": 31, "009A": 31, "00A7": 31, "00A8": 31, "00B4": 31, "00B9": 31, "00D4": 31, "00D3": 31, "00BE": 31, "00BF": 31, "00C0": 31, "00DE": 31, "00C8": 31, "00C7": 31, "00D0": 31, "00D1": 31, "0062": 400, "0094": 400, "0095": 400, "00E0": 400, "007B": 59.9, "007A": 59.9, "009E": 59.9, "009F": 59.9, "007D": 59.9, "007C": 59.9, "00B3": 59.9, "00B8": 59.9, "00C1": 59.9, "00DF": 59.9, "00E5": 59.9, "00E6": 59.9, "0096": 0.6, "0099": 0.6, "00CB": 0.6}



KEYBOARDS = {  # PID: (名称, transaction id, 接口号, 能否读充电状态) —— OpenRazer razerkbd_driver
    "0258": ("Razer BlackWidow V3 Mini HyperSpeed（有线）", 0x1F, 3, True),
    "0271": ("Razer BlackWidow V3 Mini HyperSpeed（无线）", 0x9F, 3, True),
    "02B9": ("Razer BlackWidow V4 Mini HyperSpeed（有线）", 0x1F, 3, True),
    "02BA": ("Razer BlackWidow V4 Mini HyperSpeed（无线）", 0x9F, 3, True),
    "02CD": ("Razer Joro", 0x1F, 3, True),
    "0292": ("Razer DeathStalker V2 Pro（有线）", 0x1F, 3, True),
    "0290": ("Razer DeathStalker V2 Pro（无线）", 0x9F, 2, True),
    "0298": ("Razer DeathStalker V2 Pro TKL（有线）", 0x1F, 3, True),
    "0296": ("Razer DeathStalker V2 Pro TKL（无线）", 0x9F, 2, True),
    "02D7": ("Razer BlackWidow V4 TKL HyperSpeed（有线）", 0x1F, 3, True),
    "02D5": ("Razer BlackWidow V4 TKL HyperSpeed（无线）", 0x9F, 2, True),
    "025A": ("Razer BlackWidow V3 Pro（有线）", 0x3F, 2, True),
    "025C": ("Razer BlackWidow V3 Pro（无线）", 0x9F, 2, True),
    "02D2": ("Razer BlackWidow V4 Low Profile TKL HyperSpeed（无线）", 0x9F, 2, True),
    "02D4": ("Razer BlackWidow V4 Low Profile TKL HyperSpeed（有线）", 0x1F, 3, True),
}


def build_request(transaction_id, command_class, command_id, data_size=0x02):
    """组一个 90 字节的请求报告（参数全是 0）。"""
    r = bytearray(90)
    r[1] = transaction_id
    r[5] = data_size
    r[6] = command_class
    r[7] = command_id
    crc = 0
    for b in r[2:88]:
        crc ^= b
    r[88] = crc
    return bytes(r)


def parse_response(data, command_class, command_id):
    """返回 arguments[1]；状态不是"成功"或命令对不上时返回 None。busy 返回 'busy'。"""
    if len(data) < 90:
        return None
    if data[0] == STATUS_BUSY:
        return "busy"
    if data[0] != STATUS_OK or data[6] != command_class or data[7] != command_id:
        return None
    return data[9]


class RazerMouse:
    def __init__(self, pid, infos):
        self.pid = pid
        self.kind = "keyboard" if pid in KEYBOARDS else "mouse"
        self.name, self.tid, self.interface, self.can_charge = MODELS.get(pid) or KEYBOARDS[pid]
        self.wait_ms = WAIT_MS.get(pid, 31)  # 键盘在 OpenRazer 里没有单独列，按新款接收器的等待时间
        self.paths = [i["path"] for i in infos if i.get("interface_number") in (self.interface, -1)] \
            or [i["path"] for i in infos]
        self.good_path = None

    def _query(self, h, command_class, command_id):
        """发一条读取命令并取回复。Synapse 同时在用时，读回来的可能是它那条命令的回复：
        这种情况和"设备忙"一样，再等一下重新取；还不行就把同一条读取命令再发一次（最多两次）。"""
        req = build_request(self.tid, command_class, command_id)
        for _send in range(2):
            if h.send_feature_report([0x00] + list(req)) < 0:
                raise IOError("send_feature_report 失败")
            time.sleep(max(self.wait_ms, 20) / 1000)
            for attempt in range(8):
                if attempt:
                    time.sleep(0.05)
                data = bytes(h.get_feature_report(0x00, 91))
                if len(data) == 91:
                    data = data[1:]  # 去掉 Report ID 0
                value = parse_response(data, command_class, command_id)
                if value == "busy":
                    continue
                if value is None and len(data) >= 90 and data[0] == STATUS_OK:
                    continue  # 成功的回复，但不是我们这条命令的（多半是 Synapse 的）
                if value is None and len(data) >= 90 and data[0] in (0x03, 0x04, 0x05):
                    return None  # 失败 / 超时 / 不支持：设备明确拒绝
                if value is not None:
                    return value
        return None

    def read(self):
        """返回 (电量百分比, 是否充电)。"""
        paths = [self.good_path] if self.good_path else self.paths
        problems = []
        for path in paths:
            h = hid.device()
            try:
                h.open_path(path)
                level = self._query(h, 0x07, 0x80)
                if level is None:
                    continue
                self.good_path = path
                charging = None
                if self.can_charge:
                    c = self._query(h, 0x07, 0x84)
                    charging = bool(c) if c is not None else None
                return round(level * 100 / 255), charging
            except Exception as e:
                problems.append(str(e) or type(e).__name__)
                continue  # 这个集合不收这个报告（Windows 会直接拒绝），换下一个
            finally:
                h.close()
        self.good_path = None
        if problems:
            log.warning("%s（1532:%s）读取失败：%s", self.name, self.pid, "；".join(sorted(set(problems))))
        return None, None


def present_models(skip_vidpid=()):
    """插着的、表里有的 Razer 鼠标和键盘：{pid: [hid 集合信息...]}。只枚举。"""
    if hid is None:
        return {}
    out = {}
    for info in hid.enumerate(int(VID, 16), 0):
        pid = f"{info['product_id']:04X}"
        if (pid in MODELS or pid in KEYBOARDS) and (VID, pid) not in skip_vidpid and not is_denied(VID, pid):
            out.setdefault(pid, []).append(info)
    return out

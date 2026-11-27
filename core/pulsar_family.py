"""ATK / VXE / Pulsar / Kysona 系鼠标（同一套协议）。

协议来源：
- 自己抓包（captures/compx_8k_dongle，ATK 驱动读电量）
- Linux 内核 drivers/hid/hid-pulsar.c（GPL-2.0-or-later，2026）：确认了同样的格式，并给出了型号表
  - Report ID 8，17 字节，接口 1
  - 校验 = 0x55 减去前 16 字节之和
  - 命令 0x03 读状态：回复第 6 字节 = 1 表示鼠标在线（内核驱动读电量前先查这个）
  - 命令 0x04 读电量：回复第 6 字节 = 电量（0–100），第 7 字节 = 1 表示接着线
- libatk-rs（GPLv3）：同样的 Report ID 8 / 16 字节命令结构
只发命令 0x03（读状态）和 0x04（读电量）。我们自己的 ATK 抓包里，官方驱动也发了这两条。

按芯片方案识别（思路来自 krisgfx9/BatteryHub 的 kysona 驱动，代码自己写）：
很多品牌的鼠标用同一家的方案（Compx），只是 VID/PID 不同。所以除了上面的型号表，
还会检查下面这些厂商 VID 下所有没被别的模块认领的设备：
  3554（Compx / Pulsar / Kysona / VXE / Redragon / 钛度）、373B（ATK）、3770（Hitscan）、
  33E4（G-Wolves）、3710（Pulsar 新一代）、35BB（HECATE，只限鼠标 ID）
只有同时满足下面全部条件才会发命令：
  - 有厂商自定义通道（UsagePage ≥ 0xFF00），报告描述符里 Report ID 8 的输入和输出都至少 16 字节
  - 不在禁止列表、不在排除名单里（排除名单来自 BatteryHub：这些设备说别的协议，收到鼠标命令会出问题）
  - 产品名里不带"键盘 / keyboard / headset / 耳机"
回复必须通过 0x55 校验才算数，不符合这套协议的设备不会回出合法的回复。
"""

import time

from .hidutil import Device, enumerate_vid, pick
from .i18n import tr

REPORT_ID, LENGTH, CMD_STATUS, CMD_POWER = 0x08, 17, 0x03, 0x04

MODELS = {  # (VID, PID): 名称 —— 来自 Linux 内核 hid-ids.h / hid-pulsar.c
    # Hitscan Hyperlight：同一套 17 字节帧，来自 sopparus/hitscan-battery（经 HaloBattery docs/protocols.md 整理）
    ("3770", "0200"): "Hitscan Hyperlight（接收器）",
    ("3770", "0100"): "Hitscan Hyperlight（有线）",
    ("3554", "F507"): "Pulsar 鼠标（有线）",
    ("3554", "F508"): "Pulsar 鼠标（1K 接收器）",
    ("3554", "F509"): "Pulsar 鼠标（4K 接收器）",
    ("3554", "F57C"): "Kysona M600（接收器）",
    ("3554", "F57D"): "Kysona M600（有线）",
    ("3554", "F5D5"): "Kysona M600 V2（接收器）",
    ("3554", "F58F"): "ATK VXE R1 SE+（有线）",
    ("373B", "1085"): "ATK VXE R1 SE+（接收器）",
    ("3554", "F58A"): "VXE 蜻蜓 R1 Pro（接收器）",
    ("3554", "F58C"): "VXE 蜻蜓 R1 Pro（有线）",
}


def checksum(data16):
    return (0x55 - sum(data16)) & 0xFF


def build(cmd):
    msg = bytearray(LENGTH)
    msg[0], msg[1] = REPORT_ID, cmd
    msg[16] = checksum(msg[:16])
    return bytes(msg)


def _valid(r, cmd):
    return len(r) >= LENGTH and r[0] == REPORT_ID and r[1] == cmd and r[16] == checksum(r[:16])


def parse_status(r):
    """返回 True（在线）/ False（不在线）/ None（不是状态回复）。"""
    if not _valid(r, CMD_STATUS) or r[6] > 1:
        return None
    return r[6] == 1


def parse_power(r):
    """r：收到的 17 字节（含 Report ID）。返回 (电量, 是否接着线) 或 None。"""
    if not _valid(r, CMD_POWER) or r[6] > 100 or r[7] > 1:
        return None
    return r[6], r[7] == 1


class PulsarMouse(Device):
    def candidate_paths(self):
        return pick(self.infos, interface=1, need={"output": REPORT_ID, "input": REPORT_ID})

    @staticmethod
    def _ask(h, cmd, parser):
        while h.read(64):
            pass
        if h.write(list(build(cmd))) < 0:
            return None
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            got = parser(bytes(h.read(64)))
            if got is not None:
                return got
            time.sleep(0.005)
        return None

    def query(self, h):
        h.set_nonblocking(1)
        online = self._ask(h, CMD_STATUS, parse_status)
        if online is False:
            return (None, None)  # 接收器在，鼠标休眠或关机：不再发读电量
        return self._ask(h, CMD_POWER, parse_power)


chip_enabled = True   # 托盘程序按设置里的"按芯片方案识别"开关改这个值

FAMILY_VIDS = ["3554", "373B", "3770", "33E4", "3710", "35BB"]
# 这些设备在同样的 VID 下，但说的是别的协议（来自 BatteryHub 的排除列表和 issue）
EXCLUDE = {("373B", p) for p in ("11CA", "11CB", "1203", "1204", "1178")} \
    | {("3554", "FA09"), ("3554", "FB40")}
HECATE_MICE = {"D3FA", "D3FB", "D3FC", "D3FD"}
NOT_A_MOUSE = ("keyboard", "键盘", "headset", "耳机")


def _fingerprint_paths(infos):
    """描述符完全符合这套协议的集合路径（只读描述符，不通信）。不符合就返回空列表。"""
    from .hidutil import hid, report_lengths
    good = []
    for info in infos:
        if info.get("usage_page", 0) < 0xFF00:
            continue
        h = hid.device()
        try:
            h.open_path(info["path"])
            lengths = report_lengths(h.get_report_descriptor())
        except Exception:
            continue
        finally:
            try:
                h.close()
            except Exception:
                pass
        if lengths.get(("output", REPORT_ID), 0) >= 16 and lengths.get(("input", REPORT_ID), 0) >= 16:
            good.append(info)
    # FF02:0002 是这套方案里放电量的通道，优先
    good.sort(key=lambda i: not (i.get("usage_page") == 0xFF02 and i.get("usage") == 0x0002))
    return good


class FamilyMouse(PulsarMouse):
    """不在型号表里、靠芯片方案识别出来的鼠标。只用描述符确认过的集合。"""

    chip = True

    def __init__(self, vid, pid, name, infos):
        super().__init__(vid, pid, name, infos)
        self.id = f"pulsar_family:{vid}:{pid}"

    def candidate_paths(self):
        return [i["path"] for i in self.infos]


def discover(skip_vidpid):
    found = []
    for (vid, pid), name in MODELS.items():
        if (vid, pid) in skip_vidpid:
            continue
        infos = enumerate_vid(vid).get(pid)
        if infos:
            found.append(PulsarMouse(vid, pid, name, infos))
    if chip_enabled:
        found += discover_by_chip(skip_vidpid | set(MODELS))
    return found


def discover_by_chip(skip_vidpid):
    found = []
    for vid in FAMILY_VIDS:
        for pid, infos in enumerate_vid(vid).items():
            if (vid, pid) in skip_vidpid or (vid, pid) in EXCLUDE:
                continue
            if vid == "35BB" and pid not in HECATE_MICE:
                continue
            names = " ".join((i.get("product_string") or "") for i in infos).lower()
            if any(w in names for w in NOT_A_MOUSE):
                continue
            good = _fingerprint_paths(infos)
            if not good:
                continue
            product = next((i.get("product_string") for i in infos if i.get("product_string")), "").strip()
            name = product or tr("无线鼠标", "Wireless mouse")    # "芯片方案识别"由设置窗口的标签说明，名字里不再重复
            found.append(FamilyMouse(vid, pid, name, good))
    return found

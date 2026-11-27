"""VAXEE 无线鼠标（VID 3057，所有接收器和插线的鼠标）。

我们最早只靠自己抓包支持了 3057:2002（protocol/devices.json）。这个模块覆盖其余 ID，抓包配置过的设备
会自动跳过。协议资料整理自 HeyOkay/HaloBattery（MIT）docs/protocols.md，原始来源：
stuffz/mouse-battery-monitor（电量命令）、VAXEE Control Center 网页驱动（帧格式、接收器 ID 表）、
ryanlewis/mousebatt（MIT）。和我们自己的抓包结果一致（命令 0b、第 5 字节、0–20 级）。代码是我们自己写的。

- 厂商集合 usage page 0xFF05（按集合认，接收器和插线的鼠标都能找到）。
- 请求：Feature Report 0x0e，64 字节 0e a5 <命令> 01 01 00 …（01 = 读，01 = 一个数据字节）
- 回复：Feature Report 0x0e：0e a5 <命令回显> .. .. <值>，值在第 5 字节；回显不对就不认。
- 命令 0b = 电量，0–20 级，每级 5%；命令 10 = 充电（非 0 = 插着线）。
- 接收器约 100 ms 后才把回复放进缓冲；休眠的鼠标可能不理第一次，所以隔 300 ms 再试一次。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "3057"
RECEIVERS = {"1001": "VAXEE 4K 接收器", "1002": "VAXEE 4K 接收器", "2001": "VAXEE 8K 接收器", "2002": "VAXEE 8K 接收器"}
MODELS = dict(RECEIVERS)


def request(cmd):
    buf = bytearray(64)
    buf[0], buf[1], buf[2], buf[3], buf[4] = 0x0E, 0xA5, cmd, 0x01, 0x01
    return bytes(buf)


def parse(r, cmd):
    r = list(r or [])
    if len(r) >= 6 and r[0] == 0x0E and r[1] == 0xA5 and r[2] == cmd:
        return r[5]
    return None


def ask(h, cmd):
    for attempt in range(2):
        if attempt:
            time.sleep(0.3)
        if h.send_feature_report(request(cmd)) < 0:
            continue
        time.sleep(0.1)
        value = parse(h.get_feature_report(0x0E, 64), cmd)
        if value is not None:
            return value
    return None


class VaxeeMouse(Device):
    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF05]

    def query(self, h):
        level = ask(h, 0x0B)
        if level is None or level > 20:
            return None
        charging = ask(h, 0x10)
        return level * 5, None if charging is None else charging != 0


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if (VID, pid) in skip_vidpid:
            continue
        dev = VaxeeMouse(VID, pid, "VAXEE 鼠标" + ("" if pid in RECEIVERS else "（有线）"), infos)
        if dev.candidate_paths():
            found.append(dev)
    return found

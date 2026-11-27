"""卓威（BenQ ZOWIE）无线鼠标，VID 04A5。卓威没有官方软件，协议是社区逆向出来的。

- EC-CW 系列（EC1/EC2/EC3-CW）：接收器 8006、有线 8005。
  来源：yleshchuk/zowie-battery（GPL-3.0，只借协议资料）：发不带编号的 64 字节输出报告 a5 03，
  回复 <毫伏低> <毫伏高> <电量%> ec。**a5 09 会让接收器重启并解除配对，绝对不能发；我们只发 a5 03。**
- DW 系列（U2-DW、S2-DW、EC-DW …）：接收器 800A；U2：接收器 8008；有线鼠标是其他 PID（例如 EC-DW 的 800D）。
  来源：IgnacioBarb/zowie-battery-tray（MIT，协议取自官方 DW 固件升级工具）：
  FF03 集合发 16 字节输出报告 08 b4 15 00 …，FF04 集合收输入报告 09 HH LL 00 C8 …，
  电压 = (HH × 256 + LL) × 10 毫伏；第 1 字节是 E6 或第 4 字节不是 C8 表示格式不对；电压 0 表示没连上。
  DW 不直接报百分比，我们按锂电池电压曲线估算（粗略）。
代码是我们自己写的。
"""

import time

from .hidutil import Device, enumerate_vid, hid

VID = "04A5"
EC_CW = {"8006": ("ZOWIE EC-CW", False), "8005": ("ZOWIE EC-CW", True)}
DW_RECEIVERS = {"800A": "ZOWIE DW 系列", "8008": "ZOWIE U2"}
MODELS = {**{k: v[0] for k, v in EC_CW.items()}, **DW_RECEIVERS}

# 锂电池（单节）电压 → 电量，粗略估算
CURVE = [(4150, 100), (4050, 90), (3970, 80), (3920, 70), (3870, 60), (3830, 50),
         (3790, 40), (3760, 30), (3720, 20), (3680, 10), (3600, 5), (3400, 0)]


def millivolts_to_percent(mv):
    if mv >= CURVE[0][0]:
        return 100
    for (v1, p1), (v2, p2) in zip(CURVE, CURVE[1:]):
        if v2 <= mv <= v1:
            return round(p2 + (p1 - p2) * (mv - v2) / (v1 - v2))
    return 0


def parse_cw(r):
    r = list(r or [])
    if r[:1] == [0x00] and len(r) > 4 and r[4] == 0xEC:
        r = r[1:]
    if len(r) < 4 or r[3] != 0xEC:
        return None
    mv = r[0] | (r[1] << 8)
    if mv == 0:
        return None, None                 # 鼠标没连上接收器
    return (r[2], None) if r[2] <= 100 else None


def parse_dw(r):
    r = list(r or [])
    if len(r) < 5 or r[0] != 0x09 or r[1] == 0xE6 or r[4] != 0xC8:
        return None
    mv = (r[1] * 256 + r[2]) * 10
    if mv == 0:
        return None, None
    return millivolts_to_percent(mv), None


class ZowieCW(Device):
    def __init__(self, vid, pid, name, infos, wired):
        super().__init__(vid, pid, name, infos)
        self.wired = wired

    def candidate_paths(self):
        return [i["path"] for i in self.infos if (i.get("usage_page") or 0) >= 0xFF00 or i.get("usage_page") == 0x00FF]

    def query(self, h):
        h.write(bytes([0x00, 0xA5, 0x03]) + bytes(62))
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            got = parse_cw(h.read(65, 200))
            if got is not None:
                if got[0] is not None and self.wired:
                    got = (got[0], True)
                return got
        return None


class ZowieDW(Device):
    """命令和回复在两个不同的集合上，所以自己开两个句柄，不走 Device.read 的单句柄流程。"""

    def __init__(self, vid, pid, name, infos, wired):
        super().__init__(vid, pid, name, infos)
        self.wired = wired

    def pair(self):
        cmd = [i for i in self.infos if i.get("usage_page") == 0xFF03]
        rep = [i for i in self.infos if i.get("usage_page") == 0xFF04]
        return (cmd[0]["path"], rep[0]["path"]) if cmd and rep else None

    def read(self):
        pair = self.pair()
        if not pair:
            return None, None
        out, inp = hid.device(), hid.device()
        try:
            out.open_path(pair[0])
            inp.open_path(pair[1])
            out.write(bytes([0x08, 0xB4, 0x15]) + bytes(13))
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                got = parse_dw(inp.read(16, 200))
                if got is not None:
                    if got[0] is not None and self.wired:
                        got = (got[0], True)
                    return got
            return None, None
        except Exception:
            return None, None
        finally:
            for h in (out, inp):
                try:
                    h.close()
                except Exception:
                    pass


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if (VID, pid) in skip_vidpid:
            continue
        if pid in EC_CW:
            name, wired = EC_CW[pid]
            dev = ZowieCW(VID, pid, name, infos, wired)
            if dev.candidate_paths():
                found.append(dev)
        else:
            dev = ZowieDW(VID, pid, DW_RECEIVERS.get(pid, "ZOWIE 鼠标（有线）"), infos, pid not in DW_RECEIVERS)
            if dev.pair():
                found.append(dev)
    return found

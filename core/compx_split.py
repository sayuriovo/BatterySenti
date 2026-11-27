"""用 Compx 17 字节帧、但"请求走 Feature、回复走另一个集合的 Input"的鼠标：
DAREU（260D）、iRocks M31R（14A5）、Endgame Gear XM2we（3367:1961）。

帧和 Pulsar/ATK 一样：08 <命令> 00 … <校验>，校验 = 0x55 − 前 16 字节之和；命令 03 = 连接状态、04 = 电量
（回复第 6 字节电量、第 7 字节充电）。区别在传输：FF02:0002 集合只有 Feature Report，请求作为 Feature 发；
回复是 FF01:0000 集合上的 Input Report，开头是 09（有的也用 08）。

来源（经 HeyOkay/HaloBattery（MIT）docs/protocols.md 和 providers/dareu.py、irocks.py 整理）：
- DAREU：vamyane/MousePower（MIT）dareu_compx.py，HaloBattery 在 260D:1074 上真机读到 90%。
- iRocks M31R：HaloBattery #309 里 @jimchen5209 的硬件资料；接收器关机时会回缓存值，所以先问 03，
  第 2 字节 = 0 且第 6 字节 = 1 才算在线，再读电量。有线不用问。
- Endgame Gear XM2we：okms/xm2we-linux（MIT）PROTOCOL.md；先读电量（充电会让无线链路短暂断开），再读 03；
  链路显示断开但在充电时仍算在线。HaloBattery 在 Windows 真机上确认过（90%，充电状态正确）。
- Redragon（Areson/Compx 接收器 25A7:FA07、FA08，例如 M913、M915RGB-WL）：同样的传输，回复的电量是 0..10 级（×10 = 百分比）。
  只认 FA07/FA08：FA7B/FA7C 的电量刻度不同。原始来源：Qehbr/m913-ctl、Doomguy-BFG9000/redragon-m913-battery-tray，
  以及 BatteryHub 作者对 M915RGB-WL 官方软件的抓包（官方软件显示 80% 时等级是 8）。
代码是我们自己写的。只发 03 和 04 两条读取命令。
"""

import time

from .hidutil import Device, hid

MODELS_BY_VID = {
    "260D": {"1074": ("DAREU EM901X / A950", "dareu"), "1084": ("DAREU 鼠标", "dareu"),
             "1090": ("DAREU EM901X（有线）", "dareu_cable"), "1125": ("Sharkoon Skiller SGM50W", "dareu")},
    "14A5": {"C009": ("iRocks M31R", "irocks"), "C010": ("iRocks M31R（有线）", "cable")},
    "3367": {"1961": ("Endgame Gear XM2we", "xm2we")},
    "25A7": {"FA07": ("Redragon 无线鼠标", "areson"), "FA08": ("Redragon 无线鼠标", "areson")},
}
VID = None
MODELS = {}


def vidpids():
    return {(v, p) for v, models in MODELS_BY_VID.items() for p in models}


def checksum(frame):
    return (0x55 - sum(frame[:16])) & 0xFF


def request(cmd):
    f = [0x08, cmd] + [0] * 14
    return bytes(f + [checksum(f)])


def valid(r, cmd):
    r = list(r or [])
    return len(r) >= 17 and r[0] in (0x08, 0x09) and r[1] == cmd and r[16] == checksum(r) and r[2] == 0


class SplitCompxMouse(Device):
    def __init__(self, vid, pid, name, infos, style):
        super().__init__(vid, pid, name, infos)
        self.style = style

    def pair(self):
        feats = [i for i in self.infos if i.get("usage_page") == 0xFF02 and i.get("usage") == 0x0002]
        inputs = [i for i in self.infos if i.get("usage_page") == 0xFF01 and i.get("usage") == 0x0000]
        # 只有各一个时才配对，不乱配别的集合
        return (feats[0]["path"], inputs[0]["path"]) if len(feats) == 1 and len(inputs) == 1 else None

    def ask(self, feat, inp, cmd):
        while inp.read(17, 5):        # 清掉旧报告
            pass
        if feat.send_feature_report(request(cmd)) < 0:
            return None
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            r = inp.read(17, 100)
            if valid(r, cmd):
                return list(r)
        return None

    def read(self):
        pair = self.pair()
        if not pair:
            return None, None
        feat, inp = hid.device(), hid.device()
        try:
            feat.open_path(pair[0])
            inp.open_path(pair[1])
            return self.exchange(feat, inp)
        except Exception:
            return None, None
        finally:
            for h in (feat, inp):
                try:
                    h.close()
                except Exception:
                    pass

    def exchange(self, feat, inp):
        if self.style == "irocks":
            link = self.ask(feat, inp, 0x03)
            if not link or link[6] != 1:
                return None, None             # 离线或休眠：不读接收器缓存
        power = self.ask(feat, inp, 0x04)
        if not power or power[6] > 100:
            return None, None
        level, charging = power[6], power[7] != 0
        if self.style == "areson":
            if level > 10:
                return None, None
            level *= 10
        if self.style in ("cable", "dareu_cable"):
            charging = True
        if self.style == "xm2we" and not charging:
            link = self.ask(feat, inp, 0x03)
            if link is not None and link[6] == 0:
                return None, None             # 没充电又断开：电量是接收器缓存的
        return level, charging


def discover(skip_vidpid):
    from .hidutil import enumerate_vid
    found = []
    for vid, models in MODELS_BY_VID.items():
        for pid, infos in enumerate_vid(vid).items():
            if pid in models and (vid, pid) not in skip_vidpid:
                name, style = models[pid]
                dev = SplitCompxMouse(vid, pid, name, infos, style)
                if dev.pair():
                    found.append(dev)
    return found

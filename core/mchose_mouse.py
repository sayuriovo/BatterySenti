"""MCHOSE 无线鼠标（VID 5253：L7 / M7 / A7 / K7 系列；以及 Realtek 方案的 3837 接收器 100C/100B/100A/1001/1012）。

资料来源：alexfrih/mchose-linux PROTOCOL.md（从 MCHOSE 的 M HUB 网页驱动恢复），经 HeyOkay/HaloBattery（MIT）
docs/protocols.md 和 BatteryHub 驱动注释整理（L7 Ultra 和 A5 V2 Ultra 真机确认）。代码是我们自己写的。
- 厂商集合 FF01:0001，65 字节 Feature Report 0x12；载荷 06 00 00 …，**每个载荷字节（包括补零）都要取反（^ 0xFF）**。
- 回复读回同一个 Feature 0x12：12 F9 <取反后的载荷>；载荷 = VID(2 字节小端，5253；3837 接收器上是 41E4 或 3837)、
  型号(2)、固件(4)、标志(1)、电量(1)、充电(1)。
- 鼠标睡着时接收器回显命令但载荷全 0，按"休眠"处理。每次都要重新发请求，光读不发只会读回请求本身。
3837 下的其他产品（G3 V2、键盘）协议不同，只认上面列出的接收器 ID。
"""

import time

from .hidutil import Device, enumerate_vid
from .i18n import tr

VID = None
MODELS = {}
REALTEK = {"100C", "100B", "100A", "1001", "1012"}


def vidpids():
    return {("3837", p) for p in REALTEK}       # 5253 按厂商 ID 整体认，见 discover


def request():
    return bytes([0x12, 0x06 ^ 0xFF]) + bytes([0xFF] * 63)


def parse(r, vid_fields):
    """→ (电量, 是否充电)；休眠 → (None, None)；不是回复 → None。"""
    r = list(r or [])
    if len(r) < 13 or r[0] != 0x12 or r[1] != 0xF9:
        return None
    p = [b ^ 0xFF for b in r[2:13]]
    if not any(p):
        return None, None
    if (p[0] | (p[1] << 8)) not in vid_fields or p[9] > 100:
        return None
    return p[9], p[10] != 0


class MchoseMouse(Device):
    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF01 and i.get("usage") == 0x0001]

    def query(self, h):
        fields = {0x5253} if self.vid == "5253" else {0x41E4, 0x3837}
        best = None
        for attempt in range(5):
            if attempt:
                time.sleep(0.1)
            if h.send_feature_report(request()) < 0:
                break
            time.sleep(0.12)
            got = parse(h.get_feature_report(0x12, 65), fields)
            if got and got[0] is not None:
                return got
            best = got or best
        return best


def discover(skip_vidpid):
    found = []
    for vid, allowed in (("5253", None), ("3837", REALTEK)):
        for pid, infos in enumerate_vid(vid).items():
            if (allowed is None or pid in allowed) and (vid, pid) not in skip_vidpid:
                name = next((i.get("product_string") for i in infos if i.get("product_string")), "") or tr("MCHOSE 鼠标", "MCHOSE mouse")
                dev = MchoseMouse(vid, pid, name.strip(), infos)
                if dev.candidate_paths():
                    found.append(dev)
    return found

"""HyperX Pulsefire Haste 2 Wireless（接收器 03F0:0D97、03F0:0F98）。

NGENUITY 的"universal"协议，资料整理自 HeyOkay/HaloBattery（MIT）docs/protocols.md，原始来源
PMarinov1994/ngenuity-linux-cli（从 NGENUITY 3.1.0 逆向，在 Haste 2 Wireless 上确认）。代码是我们自己写的。
- 接口 2 的厂商集合 FF00，64 字节。
- 请求 50 02（Report ID = 命令字节，再跟子命令，补零到 64）；回复 51 02：[2] 电量 0..100、
  [3] 充电状态（0 没充、1 充电、2 充满、3 充电器故障、FF 未知）。
- 链路 52 01 → 53 01 <是否连接>，0 = 休眠或关机。包与包之间至少隔 10 ms。
"""

import time

from .hidutil import Device, enumerate_vid

VID = "03F0"
MODELS = {"0D97": "HyperX Pulsefire Haste 2 Wireless", "0F98": "HyperX Pulsefire Haste 2 Wireless"}


def frame(cmd, sub):
    return bytes([cmd, sub]) + bytes(62)


def wait(h, first, sub):
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        r = list(h.read(64, 100) or [])
        if len(r) >= 4 and r[0] == first and r[1] == sub:
            return r
    return None


class HasteMouse(Device):
    def candidate_paths(self):
        return [i["path"] for i in self.infos if i.get("usage_page") == 0xFF00 and i.get("interface_number") == 2]

    def query(self, h):
        h.write(frame(0x52, 0x01))
        link = wait(h, 0x53, 0x01)
        if link is not None and link[2] == 0:
            return None, None
        time.sleep(0.01)
        h.write(frame(0x50, 0x02))
        r = wait(h, 0x51, 0x02)
        if not r or r[2] > 100:
            return None
        status = r[3]
        charging = True if status in (1, 2) else False if status == 0 else None
        return r[2], charging


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(VID).items():
        if pid in MODELS and (VID, pid) not in skip_vidpid:
            dev = HasteMouse(VID, pid, MODELS[pid], infos)
            if dev.candidate_paths():
                found.append(dev)
    return found

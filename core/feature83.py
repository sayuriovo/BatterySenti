"""用同一套 "83" Feature Report 读电量的鼠标：WLmouse、G-Wolves、LAMZU Maya X。

它们是同一家固件（Glorious Model O/D 也是这套，见 glorious_mouse.py）。协议资料整理自
HeyOkay/HaloBattery（MIT）docs/protocols.md、providers/wlmouse.py、gwolves.py、lamzu.py 的说明；
原始来源：G-Wolves 自己的网页驱动 mouse.xyz（Config/env-models.json 里的型号表和读电量函数）、
Sheroune/lamzu-battery-monitory（MIT）、LAMZU Aurora 网页驱动 lamzu.net（型号表，经 BatteryHub 驱动注释记录）、
WLmouse 用户抓包。代码是我们自己写的。

- 新协议（getBatPer）：Feature Report 0，64 字节 00 00 02 02 00 83 00 …（hidapi 前面再加 Report ID 0）
  回复 Feature Report 0：a1 00 02 02 00 83 <充电> <电量%>；状态字节不是 a1/a2 表示鼠标休眠。
- 旧协议（getOldBattery，G-Wolves 一部分型号）：00 02 8f <接收器 01 / 有线 00> 00 …
  回复 a1 02 8f .. <充电> <电量%>。
- 发给哪个集合：WLmouse、LAMZU Maya X 是 FFFF 厂商集合；G-Wolves 是"Report ID 0 的 Feature Report 正好 64 字节"
  的那个集合（网页驱动就是这样选的）。我们读报告描述符确认长度，不符合就不发。
只发这一条读电量请求。休眠的鼠标不回复，程序沿用上次读数。
"""

import time

from .hidutil import Device, enumerate_vid, hid, report_lengths

NEW, OLD = "new", "old"

WLMOUSE_VID = "36A7"
WLMOUSE = {"A880": "WLmouse Beast X Max", "A887": "WLmouse Beast X", "A868": "WLmouse Beast X Mini Pro"}

# LAMZU：373E 和 37B0 两个厂商 ID 下的鼠标都用这套（LAMZU Aurora 网页驱动 lamzu.net 的 Config/env-models.json）。
# 回复里电量为 0 表示鼠标没连上接收器。Compx 3554 上的 Atlantis 由芯片方案识别处理。
LAMZU_VIDS = ("373E", "37B0")
LAMZU_NAMES = {}
for _vid, _pids, _name in [
        ("373E", ("001C", "001D", "001E"), "LAMZU Maya X"), ("373E", ("0016",), "LAMZU Maya X V2"),
        ("37B0", ("001F",), "LAMZU Maya X V2"), ("37B0", ("0005", "000B", "000C"), "LAMZU Tachi"),
        ("37B0", ("001C", "001E"), "LAMZU Tachi Lite"), ("37B0", ("0009", "000F", "0010"), "LAMZU Inca"),
        ("37B0", ("0011", "0013", "0015"), "LAMZU Maya"), ("37B0", ("0007", "000D", "000E"), "LAMZU Paro"),
        ("37B0", ("0017", "0019", "001B"), "LAMZU Thorn"), ("37B0", ("0021", "0003", "0023", "0030", "0032", "0040"), "LAMZU Thorn V2"),
        ("37B0", ("0025", "0027"), "LAMZU Atlantis OG Champion"),
        ("37B0", ("0028", "002B", "002A", "003E", "003F"), "LAMZU Atlantis Mini"), ("37B0", ("002C", "0052"), "LAMZU Maya M"),
        ("37B0", ("003A", "003B", "0044"), "LAMZU Maya X"), ("37B0", ("003C", "0050"), "LAMZU Maya"),
        ("37B0", ("0042", "0056"), "LAMZU Orcus"), ("37B0", ("0046", "0054"), "LAMZU Mini")]:
    for _p in _pids:
        LAMZU_NAMES[(_vid, _p)] = _name
LAMZU_CABLES = {("373E", "001C")} | {("37B0", p) for p in (
    "0005", "0007", "0009", "0011", "0017", "001C", "001F", "0021", "0025", "0028", "002C", "0030", "0034", "0038",
    "003A", "003C", "003E", "0040", "0042", "0044", "0046", "0050", "0052", "0056")}

GWOLVES_VID = "33E4"
# (名称, 协议, 是否有线)。8K 共用接收器 3854 和它下面这些型号的有线 ID 都用新协议；
# 其余型号有自己的接收器，按 mouse.xyz 的 IsNewProtocol 分新旧。
GWOLVES = {"3854": ("G-Wolves 鼠标", NEW, False)}
for _pid, _name in {"5418": "HTS Plus", "5419": "HTS Plus", "5219": "HTS Plus Pro", "4718": "Lycan", "4719": "Lycan",
                    "5618": "HTXU", "5619": "HTXU", "3619": "Fenrir Pro", "3519": "Fenrir Asym",
                    "2719": "HTX Mini", "4219": "WARG"}.items():
    GWOLVES[_pid] = ("G-Wolves " + _name, NEW, True)
for _name, _proto, _receiver, _cable in [
        ("HTM Plus", NEW, "3817", ["3808"]), ("HSK Pro 2.0", NEW, "6817", ["6808"]), ("HTXU", NEW, "5617", ["5608"]),
        ("Fenrir Pro", NEW, "3617", ["3608"]), ("VUK", OLD, "3917", ["3908"]), ("HT-S2", OLD, "7913", ["7904"]),
        ("Fenrir Max", OLD, "3717", ["3708"]), ("HTS Ultra", OLD, "5317", ["5308"]), ("HTR", OLD, "7713", ["7704"]),
        ("Fenrir", OLD, "3517", ["3508"]), ("HT-S2 Pro", OLD, "7917", ["7908"]), ("HSK Pro", OLD, "5817", ["5808"]),
        ("HTX Mini", OLD, "2717", ["2708"]), ("HTS Plus", OLD, "5417", ["5408"]), ("HTX", OLD, "5717", ["5708"]),
        ("HSK Plus", OLD, "5917", ["5908"]), ("HSK Lite", OLD, "7203", ["7204"]), ("HTR Pro", OLD, "7717", ["7708"]),
        ("HSK Pro ACE", OLD, "5803", ["5804"]), ("HTS Plus ACE", OLD, "5403", ["5404"]),
        ("HTX ACE", OLD, "5703", ["5704"]), ("HSK Plus ACE", OLD, "5903", ["5904"])]:
    GWOLVES[_receiver] = ("G-Wolves " + _name, _proto, False)
    for _c in _cable:
        GWOLVES[_c] = ("G-Wolves " + _name, _proto, True)
for _pid, _name in {"5807": "HSK Pro", "5407": "HTS Plus", "5707": "HTX", "5907": "HSK Plus"}.items():
    GWOLVES[_pid] = ("G-Wolves " + _name, OLD, False)       # 同型号的第二个接收器 ID

VID = None   # 本模块覆盖三个 VID，见 vidpids()


def vidpids():
    out = {(WLMOUSE_VID, p) for p in WLMOUSE} | set(LAMZU_NAMES)
    return out | {(GWOLVES_VID, p) for p in GWOLVES}


MODELS = {}     # families.py 用 MODELS 统计；本模块的 ID 由 vidpids() 给出


def new_request():
    buf = bytearray(65)
    buf[3], buf[4], buf[6] = 0x02, 0x02, 0x83
    return bytes(buf)


def old_request(wired):
    buf = bytearray(65)
    buf[2], buf[3], buf[4] = 0x02, 0x8F, 0x00 if wired else 0x01
    return bytes(buf)


def parse_new(r):
    """→ (电量, 是否充电)；休眠 → (None, None)；不是回复 → None。有没有 Report ID 前缀都能认。"""
    r = list(r or [])
    for off in (1, 0):
        if len(r) > off + 7 and r[off + 2:off + 6] == [0x02, 0x02, 0x00, 0x83]:
            if r[off] not in (0xA1, 0xA2):
                return None, None
            charging, level = r[off + 6], r[off + 7]
            return (level, bool(charging)) if level <= 100 else None
    return None


def parse_old(r):
    r = list(r or [])
    for off in (1, 0):
        if len(r) > off + 5 and r[off:off + 3] == [0xA1, 0x02, 0x8F] and r[off + 5] <= 100:
            return r[off + 5], bool(r[off + 4])
    return None


def _feature0_is_64(info):
    h = hid.device()
    try:
        h.open_path(info["path"])
        return report_lengths(h.get_report_descriptor()).get(("feature", 0)) == 64
    except Exception:
        return False
    finally:
        try:
            h.close()
        except Exception:
            pass


class Feature83Mouse(Device):
    def __init__(self, vid, pid, name, infos, protocol=NEW, wired=False, paths=None):
        super().__init__(vid, pid, name, infos)
        self.protocol, self.wired, self._paths = protocol, wired, paths or []

    def candidate_paths(self):
        return self._paths

    def query(self, h):
        old = self.protocol == OLD
        if h.send_feature_report(old_request(self.wired) if old else new_request()) < 0:
            return None
        for _ in range(15):
            time.sleep(0.05)
            r = h.get_feature_report(0, 65)
            got = parse_old(r) if old else parse_new(r)
            if got is not None:
                if got[0] == 0 and self.vid in LAMZU_VIDS and not self.wired:
                    return None, None             # LAMZU 接收器回 0 = 鼠标没连上
                if got[0] is not None and self.wired:
                    got = (got[0], True)          # 插着线就是在充电
                return got
        return None


def discover(skip_vidpid):
    found = []
    for pid, infos in enumerate_vid(WLMOUSE_VID).items():
        if (WLMOUSE_VID, pid) in skip_vidpid:
            continue
        paths = [i["path"] for i in infos if i.get("usage_page") == 0xFFFF]
        if paths:   # WLmouse 的接收器和有线鼠标都是这个厂商 ID，按集合认
            found.append(Feature83Mouse(WLMOUSE_VID, pid, WLMOUSE.get(pid, "WLmouse 鼠标"), infos,
                                        wired=pid not in WLMOUSE, paths=paths))
    for vid in LAMZU_VIDS:
        for pid, infos in enumerate_vid(vid).items():
            if (vid, pid) in skip_vidpid:
                continue
            paths = [i["path"] for i in infos if (i.get("usage_page") or 0) >= 0xFF00 and _feature0_is_64(i)]
            if paths:
                found.append(Feature83Mouse(vid, pid, LAMZU_NAMES.get((vid, pid), "LAMZU 无线鼠标"), infos,
                                            wired=(vid, pid) in LAMZU_CABLES, paths=paths))
    for pid, infos in enumerate_vid(GWOLVES_VID).items():
        if pid in GWOLVES and (GWOLVES_VID, pid) not in skip_vidpid:
            name, protocol, wired = GWOLVES[pid]
            paths = [i["path"] for i in infos if (i.get("usage_page") or 0) >= 0xFF00 and _feature0_is_64(i)]
            if paths:
                found.append(Feature83Mouse(GWOLVES_VID, pid, name, infos, protocol, wired, paths))
    return found

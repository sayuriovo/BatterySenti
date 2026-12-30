"""调用官方 BatteryHub（krisgfx9/Wireless-Device-Battery-Monitor）读我们自己还没适配的设备。

我们不包含、也不修改它的任何代码，只运行它官方发布的程序，并读取它公开的命令行接口：
  BatteryHub.exe --json   →  打印一个 JSON 数组后退出，每项有 key、name、via、kind、percent、level、detail、
                             charging、asleep、connected、millivolts、graceSec（作者说明这些字段是稳定的，只会加字段）。
它的程序放在本程序旁边的 batteryhub 文件夹里（打包时自动从官方 GitHub Release 下载，固定版本、核对 SHA-256），
用户自己装过 BatteryHub 的也能找到。

不碰的设备：它支持注册表 HKCU\\Software\\WirelessBattery\\IgnoreDevices（"VID:PID" 用空格分隔），列在里面的设备
它完全不会打开。我们把禁止列表和我们自己正在读的设备写进去，用户原来自己写的条目保留不动。
它只读 1024 个字符，超出就会整条失效，所以写不下时不运行它（宁可少读，也不能让禁止列表失效）。

Xbox 手柄（v1.06）：它的 xbox: 结果来自 Windows.Gaming.Input 的电池报告，是真实百分比，要；
xinput: 结果只有四档，而且插线时会报假的"中"档，不要（我们自己的 core/xbox_xinput.py 会过滤）。

它的结果里蓝牙、标准 HID 电量、HeadsetControl、手机等我们自己也会读，这些丢掉，避免重复显示。

常驻：--json 每次是一个新进程，BatteryHub 托盘程序常驻时在内存里记的东西会丢。重要的两样我们这边补上：
- graceSec：设备暂时不回应（休眠）时，在这段时间内继续显示上次读数（它自己的托盘程序也是这么做的）。
- 限频：有几款设备它的驱动注释写明"最多每 N 分钟问一次"（问太勤耳机会断开、键盘不能休眠），
  它靠常驻内存计时。一次性运行时计时会丢，所以我们自己计时：没到时间就把这台设备放进忽略列表，复用上次读数。
主动推送电量的设备，它的一次性运行会等 5–6 秒（雷柏、Xenta 接收器）；雷柏我们自己常驻读。
"""

import hashlib
import json
import re
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from .config import DENY_LIST
from .paths import APP_DIR, DATA_ROOT
from .i18n import tr

log = logging.getLogger("battery")
SKIP_PREFIXES = ("bt:", "hid:", "hsc:", "airpods:", "galaxybuds:", "nothingear:", "phonelink", "xinput:")
SKIP_KINDS = ("phone",)
REG_PATH = r"Software\WirelessBattery"
REG_VALUE = "IgnoreDevices"
REG_LIMIT = 1000                 # 它的缓冲区是 1024 个宽字符
MIN_GAP = 60                     # 两次运行至少隔 60 秒
OURS_FILE = DATA_ROOT / "batteryhub_ignore.json"

# (VID, PID) → (最短间隔秒数, 它结果里这台设备的 key)。来源：它的 drivers/razer_headset.cpp（kMinIntervalMs，5 分钟）、
# drivers/atk_keyboard.cpp（kReceiverIntervalMs，10 分钟）、drivers/mchose_keyboard.cpp（10 分钟）。
THROTTLED = {("1532", pid): (300, "blackshark:" + pid)
             for pid in ("057D", "057C", "0576", "0577", "0579", "057A", "0A4E", "0A55")}
THROTTLED.update({("320F", "5088"): (600, "atk_keyboard:5088"), ("373B", "1012"): (600, "atk_keyboard:1012"),
                  ("3837", "3033"): (600, "mchose:3837:3033")})


def executable():
    candidates = [APP_DIR / "batteryhub" / "BatteryHub.exe"]
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            candidates += [Path(base) / "Programs" / "BatteryHub" / "BatteryHub.exe", Path(base) / "BatteryHub" / "BatteryHub.exe"]
    return next((p for p in candidates if p.is_file()), None)


# ---------- 忽略列表 ----------
def parse_pairs(text):
    out = []
    for part in (text or "").replace(",", " ").replace(";", " ").split():
        if ":" in part:
            v, p = part.split(":", 1)
            try:
                out.append((f"{int(v, 16):04X}", f"{int(p, 16):04X}"))
            except ValueError:
                pass
    return out


def merged_ignore(current_text, previously_ours, ours_now):
    """用户自己的条目（当前值里、不是我们上次写的）保留，再加上我们这次要的。返回 (新字符串, 能否写下)。"""
    user = [p for p in parse_pairs(current_text) if p not in set(previously_ours)]
    deny = sorted(DENY_LIST)
    pairs = []
    for p in deny + user + sorted(set(ours_now) - set(deny)):
        if p not in pairs:
            pairs.append(p)
    text = " ".join(f"{v}:{p}" for v, p in pairs)
    return text, len(text) <= REG_LIMIT


def _read_reg():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH) as k:
            return winreg.QueryValueEx(k, REG_VALUE)[0]
    except OSError:
        return ""


def _write_reg(text):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_PATH) as k:
        winreg.SetValueEx(k, REG_VALUE, 0, winreg.REG_SZ, text)


def apply_ignore(ours_now):
    """把禁止列表和我们自己读的设备写进它的忽略列表。写不下或写失败返回 False。"""
    try:
        before = [tuple(x) for x in json.loads(OURS_FILE.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        before = []
    current = _read_reg()
    text, fits = merged_ignore(current, before, ours_now)
    if not fits:
        log.warning("BatteryHub 忽略列表太长（超过 %d 字符），本轮不运行它", REG_LIMIT)
        return False
    if text != current:
        _write_reg(text)
    if parse_pairs(_read_reg()) != parse_pairs(text):
        return False
    OURS_FILE.parent.mkdir(parents=True, exist_ok=True)
    OURS_FILE.write_text(json.dumps(sorted(set(DENY_LIST) | set(ours_now))), encoding="utf-8")
    return True


# ---------- 结果 ----------
def normalize(items):
    """--json 的数组 → 我们的设备行。不认识的格式抛 ValueError。"""
    if not isinstance(items, list) or len(items) > 256:
        raise ValueError("BatteryHub 返回了未知格式")
    rows = []
    for raw in items:
        if not isinstance(raw, dict) or not isinstance(raw.get("key"), str):
            continue
        key = raw["key"]
        if key.lower().startswith(SKIP_PREFIXES) or raw.get("kind") in SKIP_KINDS:
            continue
        text = lambda name: str(raw.get(name) or "").replace("\n", " ").replace("\r", " ")[:200]
        level = raw.get("percent")
        level = level if type(level) is int and 0 <= level <= 100 else None
        connected = raw.get("connected") is not False
        asleep = raw.get("asleep") is True
        if not connected or asleep or raw.get("level"):
            level = None                         # 离线、休眠、或者只有粗略档位：不显示假的精确百分比
        kind = raw.get("kind") if raw.get("kind") in ("mouse", "headset", "keyboard", "gamepad") else "device"
        grace = raw.get("graceSec")
        rows.append({"key": key, "grace": grace if type(grace) is int and 0 < grace <= 86400 else 0,
                     "stale": False, "id": "bh:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24],
                     "name": text("name") or tr("无线设备", "Wireless device"), "kind": kind, "pct": level,
                     "charging": raw.get("charging") is True, "connected": connected, "asleep": asleep,
                     "level_text": text("level"), "detail": text("detail"), "via": text("via")})
    return rows


def present_infos():
    """插着的设备：{(VID, PID): 产品名}。只枚举，不打开设备。"""
    out = {}
    try:
        import hid
        for i in hid.enumerate():
            key = (f"{i['vendor_id']:04X}", f"{i['product_id']:04X}")
            name = (i.get("product_string") or "").strip()
            if name and len(name) > len(out.get(key, "")):
                out[key] = name
            else:
                out.setdefault(key, name)
    except Exception:
        pass
    return out


# 太常见、不能用来区分设备的词
_COMMON = {"wireless", "receiver", "dongle", "usb", "gaming", "mouse", "keyboard", "headset", "hid", "device",
           "the", "and", "for", "4g", "ghz", "2g", "rf", "bt", "bluetooth", "controller", "cable", "wired", "mice"}


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 2 and w not in _COMMON}


def guess_ids(rows, infos, excluded):
    """它的结果没有 VID/PID。按两条线索猜是哪个接收器，只有唯一对上时才认：
    1. key 里的 4 位十六进制数（多数驱动的 key 是"品牌:PID"或"品牌:VID"，例如 blackshark:057D）；
    2. 它给的设备名和接收器自报的产品名有 2 个以上相同的词（例如 "Razer BlackShark V3 X"）。
    excluded：忽略列表里的设备，它不会读，不参与匹配。"""
    candidates = {vp: name for vp, name in infos.items() if vp not in excluded}
    for row in rows:
        row["vid"] = row["pid"] = ""
        rest = row["key"].split(":", 1)[1] if ":" in row["key"] else ""
        tokens = {t.upper() for t in re.findall(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{4}(?![0-9A-Fa-f])", rest)}
        hits = [vp for vp in candidates if vp[1] in tokens] or [vp for vp in candidates if vp[0] in tokens]
        if len(hits) != 1:
            want = _words(row["name"])
            scored = sorted(((len(want & _words(n)), vp) for vp, n in candidates.items()), reverse=True)
            hits = [vp for score, vp in scored if score >= 2 and score == scored[0][0]] if scored else []
        if len(hits) == 1:
            row["vid"], row["pid"] = hits[0]
    return rows


class Runner:
    def __init__(self):
        self.last_run = 0.0
        self.last_rows = None
        self.asked = {}        # 限频设备 → 上次让它问的时间
        self.seen = {}         # key → (行, 最后一次在结果里出现的时间)

    def available(self):
        return sys.platform == "win32" and executable() is not None

    def poll(self, ours_now, force=False, present=None):
        """→ (设备行列表, 是否新结果)。没装、写不下忽略列表时返回 (None, False)；运行出错抛异常。"""
        now = time.monotonic()
        if not force and self.last_rows is not None and now - self.last_run < MIN_GAP:
            return self.last_rows, False
        exe = executable()
        if exe is None or sys.platform != "win32":
            return None, False
        infos = present_infos() if present is None else {vp: "" for vp in present}
        present = set(infos)
        held = {vp for vp in THROTTLED if vp in present and vp in self.asked
                and now - self.asked[vp] < THROTTLED[vp][0]}
        ignored = set(ours_now) | held
        if not apply_ignore(ignored):
            return None, False
        self.last_run = now
        out = subprocess.run([str(exe), "--json"], capture_output=True, timeout=60,
                             creationflags=0x08000000)       # CREATE_NO_WINDOW
        text = out.stdout.decode("utf-8", errors="replace").strip()
        rows = guess_ids(normalize(json.loads(text or "[]")), infos, ignored | set(DENY_LIST))
        for vp in THROTTLED:
            if vp in present and vp not in held:
                self.asked[vp] = now
        self.last_rows = self._remember(rows, now, {THROTTLED[vp][1] for vp in held})
        return self.last_rows, True

    def _remember(self, rows, now, held_keys):
        got = {r["key"] for r in rows}
        for r in rows:
            self.seen[r["key"]] = (r, now)
        out = list(rows)
        for key, (row, at) in list(self.seen.items()):
            if key in got:
                continue
            if key in held_keys:                 # 限频：这轮故意没问它，原样复用
                out.append(row)
            elif row["grace"] and now - at < row["grace"]:
                out.append(dict(row, stale=True))  # 暂时不回应：在 graceSec 内显示上次读数
            else:
                del self.seen[key]
        return out


def information():
    exe = executable()
    if sys.platform != "win32":
        return {"available": False, "status": tr("只能在 Windows 上使用", "Windows only")}
    if exe is None:
        return {"available": False, "status": tr("没有找到 BatteryHub（运行 start.bat 或 build_exe.bat 会自动下载）",
                                                 "BatteryHub not found (start.bat or build_exe.bat downloads it)")}
    return {"available": True, "status": tr(f"已找到：{exe}", f"Found: {exe}")}

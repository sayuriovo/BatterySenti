"""调用 HeadsetControl（Sapd/HeadsetControl，GPL-3.0）读取各品牌无线耳机的电量。

HeadsetControl 是一个独立的程序，本项目不包含它，也不复制它的代码，只调用它并读取它输出的 JSON。
用户自己从它的 GitHub Releases 页面下载 Windows 版，放到下面任意一个位置：
  项目文件夹\\tools\\headsetcontrol\\headsetcontrol.exe
  项目文件夹\\headsetcontrol.exe
  或者系统 PATH 里

输出格式（来自 HeadsetControl 的 API 文档）：
  devices[] 里每个设备有 device / vendor / product / id_vendor / id_product，
  battery: {status: BATTERY_AVAILABLE | BATTERY_CHARGING | BATTERY_UNAVAILABLE, level: 0–100 或 -1}
"""

import json
import shutil
import subprocess
import sys
import logging
from functools import lru_cache

from .paths import APP_DIR, DATA_ROOT
from .config import DENY_LIST
from .i18n import tr

# exe 旁边、项目文件夹、数据文件夹都找一下
GUESS_PATHS = [APP_DIR / "tools" / "headsetcontrol" / "headsetcontrol.exe",
               APP_DIR / "headsetcontrol.exe",
               DATA_ROOT / "headsetcontrol" / "headsetcontrol.exe"]


def find():
    for p in GUESS_PATHS:
        if p.is_file():
            return str(p)
    return shutil.which("headsetcontrol")


def parse(text):
    data = json.loads(text or "{}")
    found = []
    for d in data.get("devices", []):
        bat = d.get("battery")
        if not isinstance(bat, dict):
            continue
        vid = str(d.get("id_vendor", "")).lower().replace("0x", "").upper().zfill(4)
        pid = str(d.get("id_product", "")).lower().replace("0x", "").upper().zfill(4)
        name = d.get("device") or d.get("product") or tr("耳机", "Headset")
        status, level = bat.get("status"), bat.get("level")
        connected = status in ("BATTERY_AVAILABLE", "BATTERY_CHARGING")
        pct = level if type(level) is int and 0 <= level <= 100 and connected else None
        found.append({"id": f"headsetcontrol:{vid}:{pid}", "name": name, "vid": vid, "pid": pid,
                      "pct": pct, "charging": status == "BATTERY_CHARGING", "connected": connected})
    return found


@lru_cache(maxsize=4)
def _supports_filter(exe):
    result = subprocess.run([exe, "--help"], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=5,
                            creationflags=0x08000000 if sys.platform == "win32" else 0)
    return "--device" in result.stdout and "--battery" in result.stdout


def scan(timeout=8, excluded=()):
    exe = find()
    if not exe:
        return None  # 没装
    if not _supports_filter(exe):
        logging.getLogger("battery").warning("HeadsetControl 版本不支持定向读取，已跳过；请更新")
        return []
    import hid
    blocked = set(excluded) | set(DENY_LIST)
    pairs = sorted({(f"{i['vendor_id']:04X}", f"{i['product_id']:04X}") for i in hid.enumerate()} - blocked)
    flags = 0x08000000 if sys.platform == "win32" else 0
    found = []
    for vid, pid in pairs:
        if vid == "0000" or pid == "0000":  # HeadsetControl treats zero as a wildcard
            continue
        try:
            result = subprocess.run([exe, "-d", f"{vid}:{pid}", "-b", "-o", "JSON"],
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=timeout, creationflags=flags)
            if result.stdout.strip().startswith("{"):
                found.extend(d for d in parse(result.stdout) if (d["vid"], d["pid"]) == (vid, pid))
        except (subprocess.TimeoutExpired, ValueError, OSError):
            logging.getLogger("battery").warning("HeadsetControl 无法读取 %s:%s", vid, pid)
    return found

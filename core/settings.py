"""用户设置（settings.json）和运行状态（state.json）。

- settings.json：设置窗口写，托盘程序读。改了以后托盘程序几秒内自动生效。
- state.json：托盘程序每读完一轮电量写一次，设置窗口用它显示当前电量。
devices.json 只放设备协议，用户的选择不写进去。
"""

import copy
import json
import re
import os
import sys
import tempfile
import time

from .paths import DATA_ROOT, LOG_DIR, launch_args

SETTINGS_FILE = DATA_ROOT / "settings.json"
STATE_FILE = LOG_DIR / "state.json"
COMMAND_FILE = LOG_DIR / "command.json"   # 设置窗口 → 托盘程序的一次性指令
PID_FILE = LOG_DIR / "tray.pid"            # 托盘程序的进程号：退出命令没反应时，设置窗口可以只结束这一个进程（v0.56）

DEFAULTS = {
    "low_battery_percent": 20,
    "poll_seconds": 300,
    "taskbar_widget": True,
    "desktop_widget": False,
    "charge_animation": True,
    "web_driver_links": False,  # 设备旁边显示"网页驱动"按钮，打开厂商官网的网页驱动（v0.57，core/web_drivers.py）   # 桌面卡片充电时的动画（黄色擦过 + 流动的等高线）；关掉只显示静止的等高线
    "manual": {},               # 手动估算电量的设备（读不到电量的设备，用户自己填续航），格式见 core/manual_battery.py
    "language": "auto",         # 界面语言：auto（跟 Windows）/ zh / en，见 core/i18n.py
    "auto_bluetooth": True,
    "auto_hid_standard": True,
    "auto_families": True,
    "expanded_engine": True,
    "auto_chip": True,          # 按芯片方案识别型号表里没有的鼠标（只读描述符确认后才发读电量命令）
    "hidden_devices": [],       # 完全隐藏：托盘、任务栏电量条、桌面卡片、面板里都不显示
    "desktop_hidden": [],       # 只是不放在桌面卡片上（v1.02）：面板里还在“未在桌面显示”下面
    "taskbar_hidden": [],       # 不放在任务栏电量条上的设备（v1.02）：在电量面板里点设备切换，设置里也有开关
    "tray_icon_style": "plain", # 任务栏电量条的样子（v1.02）：plain 图标 + 百分比 / pill 胶囊进度条 / ring 数字环 / dial 刻度环
    "panel_animation": True,    # 托盘面板的过渡动画（v1.02）：桌面卡片飞进面板；关掉直接弹出
    "adapt_guide": {},          # 设置里“设备读不到电量？”引导的进度（v1.02）：展开没有、哪个标签、做完了哪几步
    "names": {},                # 用户给设备起的名字：设备 id → 名字
    "library_repo": "sayuriovo/battery-device-library",
    "library_enabled": [],
}
LIMITS = {"low_battery_percent": (5, 50), "poll_seconds": (30, 3600)}


def _write_json(path, data):
    """先写临时文件再替换，避免另一个进程读到写了一半的文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _clean_guide(value):
    """适配引导的进度：只留认识的几项，类型不对的丢掉。"""
    if not isinstance(value, dict):
        return {}
    out = {}
    if isinstance(value.get("open"), bool):
        out["open"] = value["open"]
    if value.get("tab") in ("est", "diy", "ai"):
        out["tab"] = value["tab"]
    if isinstance(value.get("step"), int) and 0 <= value["step"] <= 4:
        out["step"] = value["step"]
    if isinstance(value.get("done"), list):
        out["done"] = sorted({i for i in value["done"] if isinstance(i, int) and 0 <= i <= 4})
    for k in ("aiPath", "aiDev"):
        if isinstance(value.get(k), str):
            out[k] = value[k][:400]
    return out


def clean(data):
    """只保留认识的设置项，并把数值限制在合理范围内。"""
    out = copy.deepcopy(DEFAULTS)   # 深拷贝：里面的列表和字典被改时不能改到默认值
    for key, default in DEFAULTS.items():
        if key not in data:
            continue
        value = data[key]
        if key == "adapt_guide":
            out[key] = _clean_guide(value)
            continue
        if key == "manual":
            from .manual_battery import clean as clean_manual
            out[key] = clean_manual(value)
            continue
        if isinstance(default, bool):
            out[key] = bool(value)
        elif isinstance(default, int):
            try:
                lo, hi = LIMITS[key]
                out[key] = min(hi, max(lo, int(value)))
            except (TypeError, ValueError):
                pass
        elif isinstance(default, dict):
            if isinstance(value, dict):
                out[key] = {str(k)[:80]: str(v).strip()[:40] for k, v in list(value.items())[:200]
                            if str(v).strip()}
        elif isinstance(default, list):
            out[key] = sorted({str(v) for v in value}) if isinstance(value, list) else []
        elif isinstance(default, str):
            value = str(value).strip()
            if key == "language" and value not in ("auto", "zh", "en"):
                continue
            if key == "tray_icon_style" and value not in ("plain", "pill", "ring", "dial"):
                continue
            if key == "library_repo" and not re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", value):
                continue  # 仓库名格式不对，保留默认值
            out[key] = value
    return out


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError):
        return copy.deepcopy(DEFAULTS)


def save_settings(data):
    data = clean(data)
    _write_json(SETTINGS_FILE, data)
    return data


COMMANDS = ("refresh", "quit")


def send_command(cmd):
    """设置窗口让托盘程序做一件事（立即刷新 / 退出）。托盘程序 2 秒内会看到。"""
    if cmd not in COMMANDS:
        raise ValueError(cmd)
    _write_json(COMMAND_FILE, {"cmd": cmd, "time": time.time()})


def write_pid():
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass


def read_pid():
    try:
        return int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def take_command(max_age=30):
    """托盘程序取走指令（取走后删除）。太旧的指令忽略，避免下次启动时误执行。"""
    try:
        with open(COMMAND_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    try:
        COMMAND_FILE.unlink()
    except OSError:
        pass
    if data.get("cmd") in COMMANDS and time.time() - float(data.get("time", 0)) <= max_age:
        return data["cmd"]
    return None


def settings_mtime():
    try:
        return SETTINGS_FILE.stat().st_mtime
    except OSError:
        return None


def write_state(devices):
    _write_json(STATE_FILE, {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "devices": devices})


def read_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"updated": None, "devices": []}


# ---------------- 开机自启（写当前用户的注册表 Run 项，不需要管理员） ----------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "BatteryTray"


def autostart_command():
    import subprocess
    return subprocess.list2cmdline(launch_args("tray"))


def get_autostart():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value = winreg.QueryValueEx(key, RUN_NAME)[0]
        return bool(value)
    except OSError:
        return False


def refresh_autostart():
    """开着开机自启、但登记的是另一个位置的程序（比如以前的 pythonw battery_tray.py，或者 exe 挪了位置）：
    改成现在这个。只在用户已经开启自启时才动注册表。"""
    if sys.platform != "win32" or not get_autostart():
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        current = winreg.QueryValueEx(key, RUN_NAME)[0]
    if current != autostart_command():
        set_autostart(True)
        return True
    return False


def set_autostart(enabled):
    if sys.platform != "win32":
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
    return get_autostart()

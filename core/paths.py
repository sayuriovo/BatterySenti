"""程序文件放在哪里。

开发时（直接运行 .py）：程序文件在项目文件夹里；在 Windows 上，设置和日志也放 %LOCALAPPDATA%\\BatteryTray，
  这样把项目文件夹打包发给别人时，不会带上自己的设置、日志和设备记录（v24）。以前放在项目文件夹里的会自动搬过去。
打包成 exe 后：
- 只读的资源（界面、设备协议、抓包摘要）打包在 exe 旁边的 _internal 文件夹里；
- 会变的数据（设置、日志、社区设备库缓存）放在 %LOCALAPPDATA%\\BatteryTray，
  这样 exe 放在哪里都能写，重新打包、覆盖 exe 也不会丢设置。
这个文件只用标准库，启动失败时的报错也要靠它找到日志位置。
"""

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
APP_NAME = "BatteryTray"       # 内部名：数据文件夹、互斥体等都用它，改了老用户的设置会找不到，所以不动
DISPLAY_NAME = "BatterySenti"  # 显示给用户的名字（v0.62 起，中英文界面都用这个；以前叫"外设电量 / BatteryTray"）
OLD_DISPLAY_NAMES = ("外设电量", "BatteryTray")   # 旧版本创建的快捷方式名字，创建新快捷方式和卸载时一并删掉

if FROZEN:
    RES_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    APP_DIR = Path(sys.executable).resolve().parent
    DATA_ROOT = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME
else:
    RES_ROOT = APP_DIR = Path(__file__).resolve().parent.parent
    DATA_ROOT = (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME) if sys.platform == "win32" else APP_DIR

LOG_DIR = DATA_ROOT / "logs"


# 以前（v23 及更早）开发模式下放在项目文件夹里的个人数据
OLD_DATA = ("settings.json", "batteryhub_ignore.json", "library_cache", "logs")


def ensure_dirs():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if DATA_ROOT != APP_DIR:
        _move_old_data()


def _move_old_data():
    """把项目文件夹里旧的设置、日志搬到 DATA_ROOT；新位置已经有的，旧的直接删掉。"""
    import shutil
    for name in OLD_DATA:
        old, new = APP_DIR / name, DATA_ROOT / name
        try:
            if not old.exists():
                continue
            if new.exists():
                shutil.rmtree(old) if old.is_dir() else old.unlink()
            else:
                shutil.move(str(old), str(new))
        except OSError:
            pass   # 文件被占用等情况，下次启动再试


def _pythonw():
    exe = sys.executable
    folder, name = os.path.split(exe)
    if name.lower() == "python.exe":
        candidate = os.path.join(folder, "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def launch_args(role):
    """启动程序某个部分的命令行。role："tray"（托盘）或 "window"（设置窗口）。
    exe：BatterySenti.exe --tray；开发时：pythonw app.py --tray。"""
    flag = "--" + role
    if FROZEN:
        return [sys.executable, flag]
    return [_pythonw(), str(APP_DIR / "app.py"), flag]


def launch(role, extra=()):
    import subprocess
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    subprocess.Popen(launch_args(role) + list(extra), cwd=str(APP_DIR), creationflags=flags)

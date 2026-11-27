"""清除这个程序在电脑上留下的所有东西（程序文件夹本身由用户自己删）。

- 退出正在运行的托盘程序
- 开机自启的注册表项 HKCU\\...\\Run\\BatteryTray
- 我们写进 BatteryHub 忽略列表的条目（用户自己写的保留；只剩空值时整个删掉）
- 桌面和开始菜单的快捷方式（"BatterySenti"，以及旧版本的"外设电量" / "BatteryTray"）
- %LOCALAPPDATA%\\BatteryTray（设置、日志、电量记录）
"""

import json
import shutil
import sys
import time
from pathlib import Path


def installed():
    """安装包装的（exe 旁边有 Inno Setup 的卸载程序 unins000.exe），还是从源码运行 / 直接拿 dist 文件夹用的。"""
    from core.paths import FROZEN
    return FROZEN and (Path(sys.executable).parent / "unins000.exe").exists()


def run(quiet=False):
    from core import batteryhub
    from core.i18n import set_language, tr
    from core.paths import DATA_ROOT
    from core.settings import load_settings, set_autostart
    try:
        set_language(load_settings()["language"])      # 设置马上要删掉，先按它定好提示用哪种语言
    except Exception:
        pass
    done = []
    try:
        import settings_app
        if settings_app.tray_running():
            settings_app.Api().tray_command("quit")
            for _ in range(20):
                if not settings_app.tray_running():
                    break
                time.sleep(0.5)
            done.append(tr("退出托盘程序", "Quit the tray app") if not settings_app.tray_running() else
                        tr("[!] 托盘程序没能退出，请先手动退出再运行一次", "[!] The tray app didn't quit; quit it yourself and run this again"))
    except Exception as e:
        done.append(tr(f"[!] 检查托盘程序时出错：{e}", f"[!] Couldn't check the tray app: {e}"))
    if sys.platform == "win32":
        set_autostart(False)
        done.append(tr("删除开机自启", "Removed start with Windows"))
        try:
            ours = {tuple(x) for x in json.loads(batteryhub.OURS_FILE.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            ours = set()
        try:
            current = batteryhub._read_reg()
            keep = [p for p in batteryhub.parse_pairs(current) if p not in ours]
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, batteryhub.REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
                if keep:
                    winreg.SetValueEx(k, batteryhub.REG_VALUE, 0, winreg.REG_SZ, " ".join(f"{v}:{p}" for v, p in keep))
                else:
                    winreg.DeleteValue(k, batteryhub.REG_VALUE)
            done.append(tr("清理 BatteryHub 忽略列表", "Cleaned the BatteryHub ignore list") +
                        (tr("（保留了你自己写的条目）", " (kept your own entries)") if keep else ""))
        except OSError:
            pass
        import os
        for env, sub in (("USERPROFILE", "Desktop"), ("APPDATA", r"Microsoft\Windows\Start Menu\Programs")):
            for name in ("BatterySenti.lnk", "外设电量.lnk", "BatteryTray.lnk"):     # 现在的名字和旧版本的两个名字
                lnk = Path(os.environ.get(env, "")) / sub / name
                if lnk.is_file():
                    lnk.unlink()
                    done.append(tr(f"删除快捷方式 {lnk}", f"Removed shortcut {lnk}"))
    if DATA_ROOT.name == "BatteryTray" and DATA_ROOT.exists():
        shutil.rmtree(DATA_ROOT, ignore_errors=True)
        done.append(tr(f"删除 {DATA_ROOT}", f"Deleted {DATA_ROOT}") + ("" if not DATA_ROOT.exists() else
                    tr("（部分文件被占用，没删完）", " (some files were in use and remain)")))
    if installed():
        end = tr("完成。要把程序也删掉，在 Windows 的“设置 → 应用”里卸载 BatterySenti。",
                 "Done. To remove the app too, uninstall BatterySenti in Windows Settings → Apps.")
    else:
        end = tr("完成。程序文件夹（解压出来的那个）请自己删除。", "Done. Delete the app folder (the one you unzipped) yourself.")
    text = "\n".join(done + ["", end])
    from core.paths import FROZEN
    if quiet:
        return 0                                # 安装包卸载时调用：程序文件夹由卸载程序自己删，不弹对话框
    if FROZEN and sys.platform == "win32":     # exe 没有命令行窗口，用对话框显示结果
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "BatterySenti · 清除 / Uninstall", 0x40)
    else:
        print(text)
    return 0

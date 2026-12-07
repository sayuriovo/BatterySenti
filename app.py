"""程序入口：双击 exe（或 pythonw app.py）直接打开设置窗口，托盘程序在后台自动启动。

  BatterySenti.exe            打开窗口；托盘没在运行就顺便启动它
  BatterySenti.exe --tray     只启动托盘（开机自启用这个，不弹窗口）
  BatterySenti.exe --window   只打开窗口
  BatterySenti.exe --uninstall  清除设置、日志、开机自启和注册表项（程序文件夹自己删；加 --quiet 不弹对话框）
  BatterySenti.exe --autostart on|off  打开 / 关闭开机自启（安装包用）
关掉窗口不会退出托盘，任务栏上的电量继续显示；要彻底退出，用窗口右上角或托盘菜单里的“退出”。
开发时的 --once、--demo、--widget-test 也可以从这里传给托盘程序。
  BatterySenti.exe --crash-test [thread]  故意制造一个错误，看报错窗口（v1.04；加 thread 是在后台线程里出错）
没被接住的错误会弹 BatterySenti 自己的报错窗口（core/crash_report.py），不再是 PyInstaller 的英文 traceback 框。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

TRAY_FLAGS = {"--tray", "--once", "--demo", "--widget-test"}


def selftest():
    """打包后检查资源有没有带全（不碰设备、不开窗口）。"""
    from core import config, families, paths
    from core.settings import autostart_command
    print("资源", paths.RES_ROOT, "\n数据", paths.DATA_ROOT, "\n自启", autostart_command())
    _, devs = config.load_devices()
    for d in devs:
        print(" ", d["id"], "可用" if d["ready"] else d["problem"])
    families.simple_modules()
    import core.library, core.logitech_hidpp, core.razer_mouse, core.bluetooth, core.hid_standard  # noqa: F401
    assert (paths.RES_ROOT / "ui" / "settings.html").is_file()
    assert all(d["ready"] for d in devs)
    import core.batteryhub, core.families
    core.families.extra_modules()
    print("BatteryHub：", core.batteryhub.executable() or "没有找到（不影响我们自己适配的设备）")
    print("selftest ok")
    return 0


def crash_test(args):
    """--crash-test：故意出错，检查报错窗口。只抛一个异常，不碰设备、不改设置。"""
    if "thread" in args:
        import threading
        t = threading.Thread(target=lambda: 1 / 0, name="crash-test")
        t.start()
        t.join()
        return 0
    raise RuntimeError("BatterySenti --crash-test: this error is on purpose / 这是故意制造的错误")


def main():
    args = sys.argv[1:]
    if "--crash-test" in args:
        return crash_test(args)
    if "--uninstall" in args:
        from core import uninstall
        if "--after-window" in args:                      # 设置窗口里点"清除所有数据"：等窗口关掉，免得文件被占用
            import time
            time.sleep(2)
        return uninstall.run(quiet="--quiet" in args)     # --quiet：安装包卸载时调用，不弹结果对话框
    if "--autostart" in args:                             # --autostart on / off：安装包的"开机自动启动"选项调用
        from core.settings import set_autostart
        i = args.index("--autostart")
        set_autostart(len(args) > i + 1 and args[i + 1].lower() == "on")
        return 0
    from core.paths import ensure_dirs
    ensure_dirs()          # 也把旧版放在程序文件夹里的设置、日志搬走
    if "--selftest" in args:
        return selftest()
    if TRAY_FLAGS & set(args):
        import battery_tray
        sys.argv = [sys.argv[0]] + [a for a in args if a != "--tray"]
        return battery_tray.run()
    import settings_app
    if "--window" not in args and not settings_app.tray_running():
        from core.paths import launch
        launch("tray")
    return settings_app.main()


def run():
    """入口：装好报错窗口再启动。打包后主线程的异常由 PyInstaller 的启动器接住、弹它自己的英文框，
    不一定走 sys.excepthook，所以这里自己接住交给 crash_report。"""
    from core import crash_report
    crash_report.install()
    try:
        return main()
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException:
        crash_report.handle(*sys.exc_info())
        return 1


if __name__ == "__main__":
    sys.exit(run())

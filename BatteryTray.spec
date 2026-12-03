# PyInstaller 打包配置。不要直接运行，双击 build_exe.bat。
# 打出来的是一个文件夹 dist\BatterySenti（exe + _internal）。用文件夹模式是因为启动快，
# 也比单文件 exe 更少被杀毒软件误报。
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH)
datas = [(str(ROOT / "ui" / "settings.html"), "ui"),
         (str(ROOT / "protocol" / "devices.json"), "protocol"),
         (str(ROOT / "assets" / "app.ico"), "assets"),
         (str(ROOT / "assets" / "fonts"), "assets/fonts"),     # Saira 字体（SIL OFL，许可证一起带上）
         (str(ROOT / "CREDITS.md"), "."),
         (str(ROOT / "LICENSE"), ".")]                          # BatterySenti 本身：GPL-3.0
# 抓包只带解析好的摘要（.extracted.csv），程序启动时用它核对 devices.json 里的字节；原始 pcapng 不打包。
# v0.66：先复制到 build\trimmed 再裁剪，只留 devices.json 引用的那几帧。v0.65 及以前直接打包开发目录里的完整文件，
# 里面有同一 USB 总线上别的设备的数据（描述符、序列号，可能还有按键），不能发给别人。
import sys
sys.path.insert(0, str(ROOT))
from tools.trim_captures import trimmed_copy
_trim_root = ROOT / "build" / "trimmed"
for f in trimmed_copy(ROOT, _trim_root):
    datas.append((str(f), str(f.parent.relative_to(_trim_root))))
# v0.67：打包进去的第三方库的许可证原文（MIT/BSD/LGPL 都要求随附），收集到 _internal\licenses
from tools.collect_licenses import collect
_lic_root = ROOT / "build" / "licenses"
_lic_files, _lic_missing = collect(_lic_root)
if _lic_missing:
    raise SystemExit("这些库没找到许可证文件，先补上再打包：" + ", ".join(_lic_missing))
for f in _lic_files:
    datas.append((str(f), str(Path("licenses") / f.parent.relative_to(_lic_root))))
# 设置窗口"从官方驱动学"里的"保存 AI 向导"：battery-adapt skill 的 ZIP 和单文件说明（tools/pack_skill.py）
from tools.pack_skill import write_guide
for f in write_guide(ROOT / "build" / "ai-guide"):
    datas.append((str(f), "ai-guide"))


a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=datas,
    # 品牌模块是按名字动态加载的，PyInstaller 看不出来，要手动列出
    hiddenimports=collect_submodules("core") + ["battery_tray", "settings_app", "pystray._win32"],
    excludes=["tkinter", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)

# exe 的版本信息（文件属性"详细信息"、任务管理器里显示的名字和版本），版本号从 battery_tray.py 的 VERSION 读（v0.64 起）
import re
from PyInstaller.utils.win32.versioninfo import (VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable,
                                                 StringStruct, VarFileInfo, VarStruct)
_m = re.search(r'VERSION = "v(\d+)\.(\d+)', (ROOT / "battery_tray.py").read_text(encoding="utf-8"))
_ver = (int(_m.group(1)), int(_m.group(2)), 0, 0)
_text = f"{_m.group(1)}.{_m.group(2)}"     # 用原文，v1.01 显示成 1.01（按数字拼会变成 1.1）
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_ver, prodvers=_ver),
    kids=[StringFileInfo([StringTable("040904B0", [
              StringStruct("FileDescription", "BatterySenti"),
              StringStruct("ProductName", "BatterySenti"),
              StringStruct("FileVersion", _text),
              StringStruct("ProductVersion", _text),
              StringStruct("OriginalFilename", "BatterySenti.exe"),
              StringStruct("InternalName", "BatterySenti")])]),
          VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])

exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="BatterySenti",
          icon=str(ROOT / "assets" / "app.ico"), console=False, upx=False, version=version_info)
coll = COLLECT(exe, a.binaries, a.datas, name="BatterySenti", upx=False)

# 许可证放一份在 exe 旁边，打开文件夹就能看到
import shutil
shutil.copy2(ROOT / "LICENSE", Path(DISTPATH) / "BatterySenti" / "LICENSE.txt")

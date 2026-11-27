"""下载官方 BatteryHub（krisgfx9/Wireless-Device-Battery-Monitor，GPL-3.0）到项目的 batteryhub 文件夹。

2026-11-26：原作者的账号和仓库都访问不到了（404），下载地址失效。仓库里已经放了当初核对过的官方原版
BatteryHub.exe（和源码包一起），VERSION.txt 里的校验记录对得上，这个脚本就什么都不做。

只下载作者在 GitHub Release 发布的便携版，固定版本，核对 SHA-256，不对就不用。
解压出 BatteryHub.exe 和它的许可证文件，原样使用，不改任何字节。
它附带的 headsetcontrol.exe 不解压：耳机我们自己用 HeadsetControl 读，它的耳机结果我们也不用。

用法：python tools/get_batteryhub.py         已经有正确的文件就什么都不做
"""

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.1.0"
URL = ("https://github.com/krisgfx9/Wireless-Device-Battery-Monitor/releases/download/"
       f"v{VERSION}/BatteryHub-{VERSION}-portable.zip")
ZIP_SHA256 = "7a97a1ff0aefa895386077093b23a714df549a08fad3b1b9c37ccf2100a27026"
# 官方压缩包里 BatteryHub.exe 本身的 SHA-256。仓库里放的 exe 也要和它一致，不一致就不用
EXE_SHA256 = "c0c4d87299b6a97f610aedcf6916870b1226d59d9cf586484ff9fe63f4b8a924"
SOURCE = "https://github.com/krisgfx9/Wireless-Device-Battery-Monitor/tree/v" + VERSION
WANTED = ("BatteryHub.exe", "LICENSE.txt", "THIRD_PARTY_NOTICES.txt")
DEST = Path(__file__).resolve().parents[1] / "batteryhub"
STAMP = DEST / "VERSION.txt"


def exe_ok():
    exe = DEST / "BatteryHub.exe"
    return exe.is_file() and hashlib.sha256(exe.read_bytes()).hexdigest() == EXE_SHA256


def already_ok():
    return STAMP.is_file() and STAMP.read_text(encoding="utf-8").startswith(ZIP_SHA256) \
        and all((DEST / n).is_file() for n in WANTED) and exe_ok()


def download():
    """先用 Python 自己下载；失败（常见是 Python 不认识 Windows 证书库里的某个证书，报 CERTIFICATE_VERIFY_FAILED）
    再用 Windows 自带的 curl.exe，它走 Windows 自己的证书验证。证书验证一直开着，下载后还要核对 SHA-256。"""
    local = DEST.parent / Path(URL).name           # 用户自己用浏览器下好放在项目文件夹里的
    if local.is_file():
        return local.read_bytes()
    try:
        with urllib.request.urlopen(URL, timeout=60) as r:
            return r.read(20_000_000)
    except OSError as e:
        print(f"    Python 下载失败：{e}")
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if sys.platform == "win32" and curl.is_file():
        print("    改用 Windows 自带的 curl 下载 …")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "p.zip"
            r = subprocess.run([str(curl), "-fsSL", "--max-time", "120", "-o", str(out), URL])
            if r.returncode == 0 and out.is_file():
                return out.read_bytes()
            print(f"    curl 也失败了（返回码 {r.returncode}）")
    return None


def main():
    if already_ok():
        print(f"BatteryHub {VERSION} 已就绪：{DEST}")
        return 0
    exe = DEST / "BatteryHub.exe"
    if exe.is_file() and not exe_ok():
        print(f"[X] {exe} 的 SHA-256 和官方原版不一致，不能用。请换回官方原版文件。")
        return 1
    print(f"下载官方 BatteryHub {VERSION} …")
    data = download()
    if data is None:
        print("[!] 下载失败。不影响我们自己适配的设备，只是少了 BatteryHub 能读的那部分。\n"
              "    原作者的仓库从 2026 年 11 月起访问不到了，这个地址多半也已失效：\n    " + URL + "\n"
              "    BatterySenti 的 GitHub 仓库里 batteryhub 文件夹带着同一个官方原版 BatteryHub.exe，从那里拿就行。")
        return 1
    digest = hashlib.sha256(data).hexdigest()
    if digest != ZIP_SHA256:
        print(f"[X] 校验不对（{digest}），已丢弃。")
        return 1
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = {Path(n).name: n for n in z.namelist() if not n.endswith("/")}
        missing = [n for n in WANTED if n not in members]
        if missing:
            print(f"[X] 压缩包里缺少 {missing}")
            return 1
        DEST.mkdir(exist_ok=True)
        if hashlib.sha256(z.read(members["BatteryHub.exe"])).hexdigest() != EXE_SHA256:
            print("[X] 压缩包里的 BatteryHub.exe 校验不对，已丢弃。")
            return 1
        for name in WANTED:
            (DEST / name).write_bytes(z.read(members[name]))
    STAMP.write_text(f"{ZIP_SHA256}\nBatteryHub {VERSION}，官方发布，未修改。\n下载：{URL}\n"
                     f"源代码：{SOURCE}\n许可证：GPL-3.0（见 LICENSE.txt）\n", encoding="utf-8")
    print(f"完成：{DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

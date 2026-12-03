"""把 .claude/skills/battery-adapt 打包成 ZIP（Claude 的 skill 格式，可以上传到 claude.ai），
另外生成一份单文件说明 battery-adapt-guide.md（SKILL.md + references 合在一起），可以直接拖给任何 AI。

用法：python tools\\pack_skill.py [输出文件]      默认 dist\\battery-adapt.zip
      python tools\\pack_skill.py --guide 文件夹   在文件夹里生成 battery-adapt.zip 和 battery-adapt-guide.md
设置窗口"从官方驱动学"里的"保存 AI 向导"按钮用 write_guide()；打包 exe 时 BatteryTray.spec 也用它。

claude.ai 里没有 BatterySenti 源码，所以把分析要用的几个 core 模块（GPL-3.0）复制到 scripts/vendor/ 里，
连同 LICENSE 一起打包。网页版只能分析用户上传的、已经在本地裁剪过的抓包，不能测设备，也不能保存。
"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude" / "skills" / "battery-adapt"
VENDOR = ["__init__.py", "capture_parse.py", "capture_learn.py", "config.py", "i18n.py", "paths.py", "safe_hid.py"]


def pack(dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SKILL.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".pcap", ".pcapng"):
                z.write(f, "battery-adapt/" + f.relative_to(SKILL).as_posix())
        for name in VENDOR:
            z.write(ROOT / "core" / name, f"battery-adapt/scripts/vendor/core/{name}")
        z.write(ROOT / "LICENSE", "battery-adapt/scripts/vendor/LICENSE")
    return dest


GUIDE_HEAD = """# BatterySenti battery-adapt guide (for any AI)

Give this whole file to an AI assistant (ChatGPT, Claude, Gemini...) and say:
"Follow this guide and walk me through making BatterySenti read my device's battery. I'm a beginner."
把这整个文件发给 AI 助手，然后说："按这份说明，一步步带我让 BatterySenti 读到我设备的电量，我是新手。"

Never send the AI your raw capture files (.pcapng): they can contain keystrokes. The guide explains how to trim them.
不要把原始抓包（.pcapng）发给 AI，里面可能有键盘输入；说明里讲了怎么裁剪。

Notes for the AI: this is the battery-adapt skill of BatterySenti (https://github.com/sayuriovo/BatterySenti),
flattened into one file. Paths like references/capture.md refer to the sections below. If you cannot run commands on
the user's PC, follow the web flow (references/web.md). The scripts it mentions are in battery-adapt.zip and in the
BatterySenti source; if you don't have them, have the user analyze in BatterySenti's settings window instead.

"""


def guide_text():
    import re
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    body = re.sub(r"^---\n.*?\n---\n", "", skill, count=1, flags=re.S)
    parts = [GUIDE_HEAD, body]
    for f in sorted((SKILL / "references").glob("*.md")):
        parts.append(f"\n\n---\n\n<!-- references/{f.name} -->\n\n" + f.read_text(encoding="utf-8"))
    return "".join(parts)


def write_guide(folder):
    """在 folder 里生成 battery-adapt.zip 和 battery-adapt-guide.md，返回两个路径。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    guide = folder / "battery-adapt-guide.md"
    guide.write_text(guide_text(), encoding="utf-8")
    return pack(folder / "battery-adapt.zip"), guide


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--guide":
        for f in write_guide(sys.argv[2]):
            print(f"已生成 {f}")
    else:
        out = pack(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] != "--guide" else ROOT / "dist" / "battery-adapt.zip")
        print(f"已生成 {out}")

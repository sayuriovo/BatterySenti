"""列出电脑上的 HID 设备（只枚举，不打开任何设备，不发送任何数据）。

用法：  python tools\\list_hid.py          只显示白名单和禁止列表里的设备
        python tools\\list_hid.py --all    显示全部 HID 集合
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hid  # noqa: E402

from core.config import DENY_LIST, load_devices  # noqa: E402
from core.safe_hid import _matches  # noqa: E402


def main():
    show_all = "--all" in sys.argv
    _, devices = load_devices()
    known_vidpid = {(d["vid"], d["pid"]) for d in devices}
    rows = []
    for info in hid.enumerate():
        vid, pid = f"{info['vendor_id']:04X}", f"{info['product_id']:04X}"
        if (vid, pid) in DENY_LIST:
            tag = "禁止"
        elif any(_matches(info, d) for d in devices):
            tag = "目标集合"
        elif (vid, pid) in known_vidpid:
            tag = "同设备其他集合"
        elif show_all:
            tag = ""
        else:
            continue
        rows.append((tag, vid, pid, info.get("interface_number"),
                     f"{info.get('usage_page', 0):04X}", f"{info.get('usage', 0):04X}",
                     (info.get("product_string") or "").strip()))
    rows.sort(key=lambda r: (r[1], r[2], str(r[3]), r[4], r[5]))
    print(f"{'标记':<10}{'VID:PID':<11}{'接口':<6}{'UsagePage:Usage':<17}产品名")
    for tag, vid, pid, iface, up, u, name in rows:
        print(f"{tag:<10}{vid}:{pid:<6}{str(iface):<6}{up}:{u:<12}{name}")
    print()
    for d in devices:
        state = "可读取" if d["ready"] else f"未启用（{d['problem']}）"
        print(f"- {d['name']}：{state}")


if __name__ == "__main__":
    main()

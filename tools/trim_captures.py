"""给发布用的副本：把 captures/ 里的抓包解析结果缩到只剩 devices.json 引用的那几帧。

为什么：.extracted.csv 是整个 USB 抓包的解析，里面有同一个 USB 接口上别的设备（键盘按键、序列号、
设备描述符）；.summary.txt 也是。程序核对协议只需要被引用的请求帧和回复帧。

用法：python tools/trim_captures.py 发布副本的文件夹
只改那个文件夹里的 .extracted.csv，不动当前项目里的完整抓包。
.summary.txt、.pcapng 在复制发布副本时就不要带（build_release 里已经排除）。
"""
import csv
import json
import sys
from pathlib import Path


def trim(root):
    root = Path(root).resolve()
    devices = json.loads((root / "protocol" / "devices.json").read_text(encoding="utf-8"))["devices"]
    wanted = {}
    for dev in devices:
        br = dev.get("battery_read", {})
        for src in br.get("sources", []) + (br.get("charging_read") or {}).get("sources", []):
            if src.get("type") != "capture":
                continue
            frames = wanted.setdefault(src["capture"], set())
            frames.add(int(src["request_frame"]))
            if src.get("response_frame") is not None:
                frames.add(int(src["response_frame"]))
    for rel, frames in wanted.items():
        pcap = root / rel
        path = pcap.with_name(pcap.stem + ".extracted.csv")
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fields, rows = reader.fieldnames, [r for r in reader if int(r["frame"]) in frames]
        missing = frames - {int(r["frame"]) for r in rows}
        if missing:
            raise SystemExit(f"[X] {path.name} 里找不到帧 {sorted(missing)}")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        print(f"{path.relative_to(root)}：保留 {len(rows)} 帧")


def trimmed_copy(src_root, dst_root):
    """把 src_root 的 protocol/devices.json 和 captures/**/*.extracted.csv 复制到 dst_root 再裁剪，
    返回裁剪后的 csv 路径列表。exe 打包（BatteryTray.spec）用它，免得把完整抓包打进 exe（v0.66）。"""
    import shutil
    src_root, dst_root = Path(src_root).resolve(), Path(dst_root).resolve()
    if dst_root.exists():
        shutil.rmtree(dst_root)
    (dst_root / "protocol").mkdir(parents=True)
    shutil.copy2(src_root / "protocol" / "devices.json", dst_root / "protocol" / "devices.json")
    out = []
    for f in (src_root / "captures").rglob("*.extracted.csv"):
        target = dst_root / f.relative_to(src_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        out.append(target)
    trim(dst_root)
    # devices.json 没引用的抓包整个不要（裁剪只处理被引用的文件）
    referenced = {p for p in out if _is_referenced(dst_root, p)}
    for p in set(out) - referenced:
        p.unlink()
    return sorted(referenced)


def _is_referenced(root, csv_path):
    devices = json.loads((root / "protocol" / "devices.json").read_text(encoding="utf-8"))["devices"]
    for dev in devices:
        br = dev.get("battery_read", {})
        for src in br.get("sources", []) + (br.get("charging_read") or {}).get("sources", []):
            if src.get("type") == "capture":
                pcap = root / src["capture"]
                if pcap.with_name(pcap.stem + ".extracted.csv") == csv_path:
                    return True
    return False


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    trim(sys.argv[1])

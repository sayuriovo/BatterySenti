"""把本地 protocol/devices.json 里的设备定义导出成"社区设备库"格式，用来上传到 GitHub 仓库。

用法：
    python tools\\make_library.py 输出文件夹 [设备id ...]
    例：python tools\\make_library.py library_repo vaxee_8k_receiver compx_8k_dongle

    导出"从官方驱动学"保存的定义（%LOCALAPPDATA%\\BatteryTray\\learned\\，battery-adapt skill 用）：
    python tools\\make_library.py 输出文件夹 --learned learned_3057_2002 --author GitHub用户名 [--id 新id] [--notes 说明]

隐私：抓包解析文件（.extracted.csv）里可能有键盘按键、设备序列号等，
导出时证据文件**只保留定义里引用的那几帧**（请求帧和回复帧），其他全部丢掉。

如果输出文件夹里已经有设备库，会合并进去并重新计算 library.json 里的校验值。
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import DEVICES_FILE, check_device  # noqa: E402

FIELDS = ["frame", "time", "device", "dir", "ep", "transfer", "request",
          "report_type", "report_id", "interface", "length", "hex"]
KEEP_KEYS = ["id", "name", "kind", "vid", "pid", "interface", "collections", "usage_page", "usage",
             "battery_read", "author", "notes"]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export_device(dev, out, base=ROOT, lib_id=None):
    """base：定义里 captures/... 路径的根目录（项目文件夹，或学到的定义所在的 learned 文件夹）。"""
    lib_id = lib_id or dev["id"]
    br = json.loads(json.dumps(dev["battery_read"]))
    wanted = {}   # 本地证据文件 -> 要保留的帧号（电量和充电状态两条报文一起算）

    def relink(block):
        new_sources = []
        for src in block.get("sources", []):
            if src.get("type", "capture" if "capture" in src else "reference") != "capture":
                new_sources.append(src)
                continue
            pcap = Path(base) / src["capture"]
            frames = wanted.setdefault(pcap.with_name(pcap.stem + ".extracted.csv"), set())
            frames.add(int(src["request_frame"]))
            if src.get("response_frame") is not None:
                frames.add(int(src["response_frame"]))
            new_sources.append(dict(src, capture=f"captures/{lib_id}/{pcap.name}"))
        block["sources"] = new_sources
        block.pop("_说明", None)

    relink(br)
    if br.get("charging_read"):
        relink(br["charging_read"])
    evidence = []
    for csv_in, frames in wanted.items():
        with open(csv_in, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if int(r["frame"]) in frames]
        rows.sort(key=lambda r: int(r["frame"]))
        csv_out = out / f"captures/{lib_id}/{csv_in.name}"
        csv_out.parent.mkdir(parents=True, exist_ok=True)
        with open(csv_out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        evidence.append(csv_out)
    data = {k: dev[k] for k in KEEP_KEYS if k in dev and k != "battery_read"}
    data["id"] = lib_id
    data["battery_read"] = br
    data.setdefault("author", "")
    data.setdefault("notes", "")
    dev_file = out / f"devices/{lib_id}.json"
    dev_file.parent.mkdir(parents=True, exist_ok=True)
    dev_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # 导出后马上用导出文件夹自己做一次来源核对
    checked = check_device(data, base=out, require_capture=True)
    if not checked["ready"]:
        raise SystemExit(f"{lib_id} 导出后核对失败：{checked['problem']}")
    return dev_file, sorted(set(evidence))


def rebuild_index(out):
    entries = []
    for dev_file in sorted((out / "devices").glob("*.json")):
        lib_id = dev_file.stem
        ev = sorted((out / "captures" / lib_id).glob("*.extracted.csv"))
        entries.append({
            "file": dev_file.relative_to(out).as_posix(), "sha256": sha256(dev_file),
            "evidence": [{"file": e.relative_to(out).as_posix(), "sha256": sha256(e)} for e in ev],
        })
    index = {"schema": 1, "name": "BatterySenti 社区设备库", "devices": entries}
    (out / "library.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return index


def export_learned(out, raw_id, author, lib_id=None, notes=""):
    """导出一个"从官方驱动学"保存的定义。证据同样只保留引用的帧。"""
    from core import capture_learn
    data = json.loads(capture_learn.LEARNED_FILE.read_text(encoding="utf-8"))
    dev = next((d for d in data["devices"] if d.get("id") == raw_id), None)
    if dev is None:
        raise SystemExit(f"学到的定义里没有 {raw_id}")
    checked = check_device(dev, base=capture_learn.LEARNED_DIR, require_capture=True)
    if not checked["ready"]:
        raise SystemExit(f"{raw_id} 没通过证据核对：{checked['problem']}")
    lib_id = lib_id or raw_id
    dev = dict(dev, author=author, notes=notes or dev.get("notes", ""))
    for old in (out / "captures" / lib_id).glob("*.extracted.csv"):
        old.unlink()
    return export_device(dev, out, base=capture_learn.LEARNED_DIR, lib_id=lib_id)


def _opt(args, name):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            raise SystemExit(f"{name} 后面要写值")
        val = args[i + 1]
        del args[i:i + 2]
        return val
    return None


def main():
    args = sys.argv[1:]
    learned = _opt(args, "--learned")
    author, lib_id, notes = _opt(args, "--author"), _opt(args, "--id"), _opt(args, "--notes")
    if not args:
        raise SystemExit(__doc__)
    out = Path(args[0]).resolve()
    if learned:
        if not author:
            raise SystemExit("导出学到的定义要写 --author 你的GitHub用户名")
        f, ev = export_learned(out, learned, author, lib_id, notes or "")
        print(f"导出 {learned}：{f.relative_to(out)}，证据 {len(ev)} 个文件")
        index = rebuild_index(out)
        print(f"完成：设备库里共 {len(index['devices'])} 个设备。")
        return
    wanted = set(args[1:])
    data = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
    done = 0
    for dev in data["devices"]:
        if wanted and dev["id"] not in wanted:
            continue
        if not dev.get("battery_read"):
            continue
        # 同一个设备重新导出：先清掉旧的证据，避免重复追加
        for old in (out / "captures" / dev["id"]).glob("*.extracted.csv"):
            old.unlink()
        f, ev = export_device(dev, out)
        print(f"导出 {dev['id']}：{f.relative_to(out)}，证据 {len(ev)} 个文件")
        done += 1
    index = rebuild_index(out)
    print(f"完成：设备库里共 {len(index['devices'])} 个设备（这次导出 {done} 个）。把 {out} 整个上传到 GitHub 仓库。")


if __name__ == "__main__":
    main()

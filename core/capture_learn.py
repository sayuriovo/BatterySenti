"""从用户自己抓的包里学会读电量：找出官方驱动问电量的那条命令，和回复里哪个字节是电量。

用法（设置窗口的"从官方驱动学"向导调用）：
    result = analyze([("a.pcapng", 63), ("b.pcapng", 41)], "3554", "F517")
    if result["ok"]:
        dev = save(result, name="Scyrox V8", kind="mouse")

安全规则（和 devices.json 一样，见 core/config.py）：
- 只用官方驱动自己发过的命令，原样发，不改任何字节；禁止列表里的设备直接拒绝。
- 只挑"回复里能找到电量"的命令。官方驱动打开时也可能把设置写一遍给设备，那种命令的回复里没有跟着电量走的字节，挑不上。
- 必须有两个电量不同的抓包才能保存：命令两次完全一样，电量字节在两次里都对得上各自填的电量，而且值真的变了。
  只有一个抓包时可能碰巧对上一条"把设置写回设备"的命令，以后定时重发它会把用户后来改的设置改回去，所以只给预览、不保存。
- 同一个抓包里，同一条命令的回复在电量那个位置必须每次都一样（抓包那一两分钟电量不会变），用来排除计数器。
- 保存的定义附带抓包证据（只留用到的几帧，原始抓包文件不复制，因为里面可能有键盘输入），
  和社区设备库一样逐字节核对（config.check_device(require_capture=True)）。

找电量的思路和 tools/extract_reports.py 的 --find 一样（我们适配 VAXEE、BlackShark V3 Pro 时就是这样手动找的），这里自动化了。
"""

import csv
import json
import time
from pathlib import Path

from .capture_parse import CSV_COLUMNS, CaptureError, parse_file
from .config import ConfigError, check_device, is_denied, norm_id
from .i18n import tr
from .paths import DATA_ROOT

LEARNED_DIR = DATA_ROOT / "learned"
LEARNED_FILE = LEARNED_DIR / "devices.json"
PAIR_WINDOW = 1.0           # 命令发出后多久以内的回复算它的
SCALE_ORDER = ["percent", "0-255", "max:20", "max:10"]      # 同样对得上时优先哪种刻度


def _scale_values(scale, pct):
    """电量 pct 在这种刻度下可能存成的值（官方软件有的四舍五入，有的向下取整）。"""
    if scale == "percent":
        return {pct}
    if scale == "0-255":
        v = pct * 255 / 100
        return {int(v), int(v) + 1, round(v)} & set(range(256))
    n = int(scale[4:])
    v = pct * n / 100
    return {int(v), min(n, int(v) + 1)}


def _kind(row):
    """这一行是哪种请求 / 回复。返回 (请求 method, 回复 method) 里对应的一个，或 None。"""
    if row["dir"] == "OUT":
        if row["transfer"] == "CTRL" and row["request"] == "SET_REPORT":
            return {"Feature": "feature", "Output": "output"}.get(row["report_type"])
        if row["transfer"] == "INT":
            return "output"
        return None
    if row["transfer"] == "CTRL" and row["request"] == "GET_REPORT" and row["report_type"] == "Feature":
        return "feature"
    if row["transfer"] == "INT":
        return "input"
    return None


def _target_devices(rows, descriptors, vid, pid):
    want = f"{vid}:{pid}"
    hits = [d for d, ids in descriptors.items() if want in ids]
    if hits:
        return hits, True
    # 抓包里没有设备描述符（开始抓包后没重新插拔、USBPcap 也没补发）：所有设备都试，靠后面的条件筛
    return sorted({r["device"] for r in rows}), False


def _pairs(rows, devices):
    """(命令行, 回复行) 对：命令之后 1 秒内、下一条同类命令之前，同一设备上类型对得上的回复。"""
    out = []
    by_dev = {}
    for r in rows:
        if r["device"] in devices:
            by_dev.setdefault(r["device"], []).append(r)
    for seq in by_dev.values():
        for i, r in enumerate(seq):
            req_kind = _kind(r)
            if r["dir"] != "OUT" or req_kind is None:
                continue
            want = "feature" if req_kind == "feature" else "input"
            t0 = float(r["time"])
            for nxt in seq[i + 1:]:
                if float(nxt["time"]) - t0 > PAIR_WINDOW:
                    break
                if nxt["dir"] == "OUT" and _kind(nxt) == req_kind:
                    break
                if nxt["dir"] == "IN" and _kind(nxt) == want:
                    out.append((r, nxt))
                    if want == "feature":
                        break
    return out


def _common_prefix(hexes):
    first = hexes[0]
    n = len(first)
    for h in hexes[1:]:
        n = min(n, len(h))
        for i in range(0, n, 2):
            if h[i:i + 2] != first[i:i + 2]:
                n = i
                break
    return first[:n - n % 2]


def analyze(captures, vid, pid):
    """captures：[(抓包文件路径, 官方驱动当时显示的电量), ...]，一到三个。
    返回 dict：ok、message（给用户看的结论）、warnings、best（找到的读法）、others（其他可能的读法数量）。"""
    vid, pid = norm_id(vid), norm_id(pid)
    if is_denied(vid, pid):
        return {"ok": False, "message": tr("这个设备在禁止列表里，不会去读它。", "This device is on the do-not-touch list and is never read.")}
    if not captures:
        return {"ok": False, "message": tr("至少选一个抓包文件。", "Choose at least one capture file.")}
    parsed = []
    warnings = []
    for path, pct in captures:
        try:
            pct = int(pct)
        except (TypeError, ValueError):
            pct = 0
        if not 1 <= pct <= 100:
            return {"ok": False, "message": tr("电量要填 1 到 100 之间的整数。", "The level must be a whole number from 1 to 100.")}
        try:
            rows, descriptors = parse_file(path)
        except (CaptureError, OSError) as e:
            return {"ok": False, "message": f"{Path(path).name}：{e}"}
        devices, by_descriptor = _target_devices(rows, descriptors, vid, pid)
        if not by_descriptor:
            warnings.append(tr(f"{Path(path).name} 里没有设备描述符，认不出哪个是 {vid}:{pid}，所有设备一起找了。"
                               "下次开始抓包后把接收器拔下来再插上，结果更可靠。",
                               f"{Path(path).name} has no device descriptors, so {vid}:{pid} couldn't be told apart and every device "
                               "was searched. Next time, unplug and replug the receiver after starting the capture."))
        parsed.append({"path": Path(path), "pct": pct, "rows": rows, "pairs": _pairs(rows, set(devices))})

    # 每个抓包里：按 (命令, 回复类型, 位置, 刻度) 汇总对得上的回复
    per_capture = []
    for ci, cap in enumerate(parsed):
        found = {}
        for req, resp in cap["pairs"]:
            data = bytes.fromhex(resp["hex"])
            reqb = bytes.fromhex(req["hex"])
            for off, val in enumerate(data):
                if off == 0:
                    continue        # 第 0 字节通常是 Report ID
                for scale in SCALE_ORDER:
                    if val not in _scale_values(scale, cap["pct"]):
                        continue
                    if off < len(reqb) and reqb[off] == val:
                        continue    # 回复只是把命令原样带回来
                    key = (_kind(req), req["report_id"], req["interface"], req["hex"], _kind(resp), off, scale)
                    found.setdefault(key, []).append((req, resp, val, ci))
        # 同一个抓包里，这个位置每次都必须是同一个值
        per_capture.append({k: v for k, v in found.items() if len({x[2] for x in v}) == 1})

    common = set(per_capture[0])
    for pc in per_capture[1:]:
        common &= set(pc)
    # 同一条命令的回复在同一位置，所有抓包合起来；回复开头相同的部分作为识别回复的前缀
    candidates = []
    for key in common:
        hits = [h for pc in per_capture for h in pc[key]]
        off = key[5]
        prefix = _common_prefix([h[1]["hex"][:off * 2] for h in hits])
        if len(prefix) < 2:
            continue
        values = {h[2] for h in hits}
        candidates.append({"key": key, "hits": hits, "prefix": prefix[:32], "changes": len(values) > 1})
    if not candidates:
        msg = tr("没有找到。可能的原因：抓包时官方驱动没去读电量（要在抓包开始以后再打开驱动）；"
                 "填的电量和驱动显示的不一样；或者这个设备的电量不是这样回的。",
                 "Nothing found. Possible reasons: the driver didn't read the battery during the capture (open the driver after "
                 "starting the capture); the level entered differs from what the driver showed; or this device reports its "
                 "battery some other way.")
        if len(captures) > 1:
            msg += tr(" 也可以先只用一个抓包试试。", " You can also try with just one capture.")
        return {"ok": False, "message": msg, "warnings": warnings}

    distinct_pcts = len({c["pct"] for c in parsed})

    def rank(c):
        key = c["key"]
        return (c["changes"], -SCALE_ORDER.index(key[6]), len(c["hits"]), -key[5])
    candidates.sort(key=rank, reverse=True)
    best = candidates[0]
    tied = [c for c in candidates[1:] if rank(c)[:2] == rank(best)[:2]]
    confirmed = distinct_pcts >= 2 and best["changes"] and not tied
    if tied:
        warnings.append(tr(f"还有 {len(tied)} 个位置也对得上，挑了最像的一个。电量变了以后再抓一次能分清楚。",
                           f"{len(tied)} other position(s) also match; the most likely one was picked. Another capture at a "
                           "different level will tell them apart."))
    elif distinct_pcts < 2:
        warnings.append(tr("只有一个电量的抓包，可能碰巧对上，还不能保存。等电量变了（差 10% 以上）再抓一次，两个文件一起导进来。",
                           "With only one battery level this may be a coincidence, so it can't be saved yet. Capture again after "
                           "the level changes by 10% or more and import both files."))
    elif not best["changes"]:
        warnings.append(tr("两次抓包里这个字节的值一样，看不出它跟着电量变。电量差大一点再抓一次。",
                           "This byte has the same value in both captures, so it can't be shown to follow the battery. "
                           "Capture again with a bigger difference in level."))
    return {"ok": True, "confirmed": bool(confirmed), "savable": bool(confirmed), "warnings": warnings, "best": best,
            "others": len(candidates) - 1, "vid": vid, "pid": pid, "captures": parsed,
            "message": _describe(best, confirmed)}


def _describe(best, confirmed):
    req_kind, _, _, req_hex, resp_kind, off, scale = best["key"]
    kind = "Feature" if req_kind == "feature" else "Output"
    if scale == "percent":
        scale_text = tr("直接是百分比", "a percentage")
    elif scale == "0-255":
        scale_text = tr("0–255 换算成百分比", "0–255, converted to a percentage")
    else:
        scale_text = tr(f"0–{scale[4:]} 级换算成百分比", f"0–{scale[4:]} steps, converted to a percentage")
    return tr(f"{'找到了，两次抓包都对得上' if confirmed else '很可能是这个'}：官方驱动发 {len(req_hex) // 2} 字节的"
              f" {kind} 命令（开头 {req_hex[:12]}），设备回复的第 {off} 字节是电量（{scale_text}）。",
              f"{'Found it; both captures match' if confirmed else 'Probably this one'}: the driver sends a {len(req_hex) // 2}-byte "
              f"{kind} command (starting {req_hex[:12]}), and byte {off} of the reply is the battery ({scale_text}).")


def build_definition(result, name, kind, collections=None):
    """把分析结果做成 devices.json 格式的定义，和要保存的证据行。不写文件。"""
    best = result["best"]
    req_kind, req_rid, iface, req_hex, resp_kind, off, scale = best["key"]
    vid, pid = result["vid"], result["pid"]
    dev_id = f"learned_{vid}_{pid}".lower()
    req0, resp0 = best["hits"][0][0], best["hits"][0][1]
    req_report_id = req_rid if req_rid != "" else int(req_hex[:2], 16)
    resp_report_id = resp0["report_id"] if resp0["report_id"] != "" else int(resp0["hex"][:2], 16)
    gaps = [float(r["time"]) - float(q["time"]) for q, r, _, _ in best["hits"]]
    response = {"method": resp_kind, "report_id": int(resp_report_id), "length": len(resp0["hex"]) // 2,
                "match_prefix": best["prefix"], "battery_offset": off, "battery_scale": scale}
    if resp_kind == "feature":
        # 官方驱动发命令后隔多久去取回复；按最长的那次再多留一点，最多半秒
        response["delay_ms"] = int(min(500, max(50, max(gaps) * 1000 * 1.5)))
    else:
        response["timeout_ms"] = 1000
    sources, evidence = [], {}
    for ci, cap in enumerate(result["captures"]):
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in cap["path"].stem)[:40] or "capture"
        rel = f"captures/{dev_id}/{ci + 1}_{stem}.pcapng"
        hits = [h for h in best["hits"] if h[3] == ci][:3]       # 每个抓包留 3 组就够核对
        for q, r, _, _ in hits:
            sources.append({"type": "capture", "capture": rel,
                            "request_frame": q["frame"], "response_frame": r["frame"]})
            evidence.setdefault(rel, {})[q["frame"]] = q
            evidence[rel][r["frame"]] = r
    dev = {
        "id": dev_id, "name": name.strip()[:40] or f"{vid}:{pid}", "kind": kind, "vid": vid, "pid": pid,
        "battery_read": {
            "_说明": "设置窗口“从官方驱动学”根据用户自己的抓包生成",
            "sources": sources,
            "request": {"method": req_kind, "report_id": int(req_report_id), "hex": req_hex},
            "response": response,
        },
        "learned": {"confirmed": result["confirmed"], "pcts": [c["pct"] for c in result["captures"]],
                    "created": time.strftime("%Y-%m-%d %H:%M")},
    }
    if iface != "":
        dev["interface"] = int(iface)
    dev["collections"] = collections or []
    return dev, evidence


def vendor_collections(vid, pid, interface=None):
    """这个设备在系统里有哪些 HID 集合（usage page / usage）。只枚举，不打开，不通信。
    厂商自定义的集合（usage page ≥ FF00）优先；没有的话就用这个接口上全部集合。"""
    try:
        import hid
        infos = hid.enumerate(int(vid, 16), int(pid, 16))
    except Exception:
        return []
    if interface is not None:
        infos = [i for i in infos if i.get("interface_number") == interface] or infos
    cols = [(f"{i.get('usage_page', 0):04X}", f"{i.get('usage', 0):04X}") for i in infos]
    vendor = [c for c in cols if int(c[0], 16) >= 0xFF00]
    out = []
    for page, usage in (vendor or cols):
        if {"usage_page": page, "usage": usage} not in out:
            out.append({"usage_page": page, "usage": usage})
    return out


def load_all():
    """学到的定义（只返回通过核对的），和社区设备库一样的格式。"""
    try:
        data = json.loads(LEARNED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for raw in data.get("devices", []):
        dev = check_device(raw, base=LEARNED_DIR, require_capture=True)
        dev["id"] = "learned:" + raw["id"]
        dev["origin"] = "learned"
        dev["learned"] = raw.get("learned", {})
        out.append(dev)
    return out


def _read_file():
    try:
        data = json.loads(LEARNED_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data.get("devices"), list) else {"devices": []}
    except (OSError, ValueError, AttributeError):
        return {"devices": []}


def save(result, name, kind, collections=None):
    """写进 %LOCALAPPDATA%\\BatteryTray\\learned\\。同一个 VID:PID 以前学过的会被替换。返回核对后的定义。"""
    if not result.get("savable"):
        raise ConfigError(tr("需要两个电量不同、都对得上的抓包才能保存", "Saving needs two matching captures at different levels"))
    dev, evidence = build_definition(result, name, kind, collections)
    if not dev["collections"]:
        raise ConfigError(tr("系统里找不到这个设备的 HID 集合，接收器要插着才能保存",
                             "Windows doesn't list this device right now; plug the receiver in to save"))
    folder = LEARNED_DIR / "captures" / dev["id"]
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.extracted.csv"):
        old.unlink()
    for rel, rows in evidence.items():
        path = LEARNED_DIR / rel
        with open(path.with_name(path.stem + ".extracted.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
            w.writeheader()
            for frame in sorted(rows):
                w.writerow(rows[frame])
    checked = check_device(dev, base=LEARNED_DIR, require_capture=True)
    if not checked["ready"]:
        raise ConfigError(checked["problem"] or tr("定义没有通过核对", "The definition failed its check"))
    data = _read_file()
    data["devices"] = [d for d in data["devices"] if d.get("id") != dev["id"]] + [dev]
    LEARNED_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LEARNED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LEARNED_FILE)
    return checked


def delete(dev_id):
    """dev_id 可以带 "learned:" 前缀。证据文件一起删。"""
    raw_id = dev_id.split(":", 1)[1] if dev_id.startswith("learned:") else dev_id
    data = _read_file()
    data["devices"] = [d for d in data["devices"] if d.get("id") != raw_id]
    if LEARNED_FILE.exists():
        LEARNED_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    folder = LEARNED_DIR / "captures" / raw_id
    if folder.is_dir():
        for f in folder.iterdir():
            f.unlink()
        folder.rmdir()

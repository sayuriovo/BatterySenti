"""把 Wireshark/USBPcap 抓包（.pcapng）解析成表格，帮你找出电量报文。
这个脚本只读文件，不和任何设备通信。需要安装 Wireshark（自带 tshark）。

第 1 步：看抓包里有哪些 USB 设备地址
    python tools\\extract_reports.py captures\\razer\\xxx.pcapng --list-devices

第 2 步：只看某个设备（地址形如 1.5），并在设备回复里查找电量数值
    python tools\\extract_reports.py captures\\razer\\xxx.pcapng --device 1.5 --find 85

输出（和抓包文件放在一起）：
    xxx.extracted.csv   每一个带数据的包（引用抓包帧号时，程序会用它核对字节）
    xxx.summary.txt     按设备汇总：主机发出的每种报文、设备对应的回复、电量数值所在位置
"""

import argparse
import csv
import os
import shutil
import string
import subprocess
import sys
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

WANTED_FIELDS = [
    "frame.number", "frame.time_relative", "usb.src", "usb.dst", "usb.transfer_type",
    "usb.endpoint_address", "usb.request_in", "usb.control_stage",
    "usb.data_len", "usb.usbpcap_header_len",
    "usb.setup.bRequest", "usb.setup.wValue", "usb.setup.wIndex", "usb.setup.wLength",
    "usbhid.setup.bRequest", "usbhid.setup.ReportType", "usbhid.setup.ReportID",
    "usbhid.setup.wIndex", "usbhid.setup.wLength",
    "usb.data_fragment", "usbhid.data", "usb.capdata", "usb.control.Response",
    "usb.idVendor", "usb.idProduct",
]
PAYLOAD_FIELDS = ["usb.data_fragment", "usbhid.data", "usb.capdata", "usb.control.Response"]
TRANSFER = {0: "ISO", 1: "INT", 2: "CTRL", 3: "BULK"}
HID_REQ = {0x01: "GET_REPORT", 0x09: "SET_REPORT", 0x02: "GET_IDLE", 0x0A: "SET_IDLE",
           0x03: "GET_PROTOCOL", 0x0B: "SET_PROTOCOL", 0x06: "GET_DESCRIPTOR"}
REPORT_TYPE = {1: "Input", 2: "Output", 3: "Feature"}
CSV_COLUMNS = ["frame", "time", "device", "dir", "ep", "transfer", "request",
               "report_type", "report_id", "interface", "length", "hex"]


def find_tshark(given=None):
    """按顺序找 tshark.exe：--tshark 参数、环境变量 TSHARK、PATH、各个盘的常见安装位置。"""
    candidates = [given, os.environ.get("TSHARK"), shutil.which("tshark")]
    for drive in string.ascii_uppercase:
        for sub in (r"Program Files\Wireshark", r"Program Files (x86)\Wireshark", "Wireshark"):
            candidates.append(rf"{drive}:\{sub}\tshark.exe")
    for p in candidates:
        if p and Path(p).is_file():
            return p
    sys.exit("找不到 tshark.exe。\n"
             "1. 在文件资源管理器里搜索 tshark.exe，找到后这样运行：\n"
             "   python tools\\extract_reports.py 抓包文件 --tshark \"tshark.exe 的完整路径\" ...\n"
             "2. 如果电脑上没有 tshark.exe，重新运行 Wireshark 安装包，在组件列表里勾选 TShark。")


def available_fields(tshark):
    out = subprocess.run([tshark, "-G", "fields"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    names = {line.split("\t")[2] for line in out.splitlines() if line.count("\t") >= 2}
    return [f for f in WANTED_FIELDS if f in names]


def to_int(text):
    if text in (None, ""):
        return None
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text, 16)
        except ValueError:
            return None


def clean_hex(text):
    return "".join(ch for ch in (text or "").lower() if ch in "0123456789abcdef")


def raw_payloads(pcap, wanted):
    """直接读 pcap/pcapng 文件，取出指定帧去掉 USBPcap 头以后的数据。
    有些回复（比如 GET_REPORT 的结果）tshark 不放进任何字段，只能这样拿。"""
    data = Path(pcap).read_bytes()
    out, frame = {}, 0

    def take(pkt):
        nonlocal frame
        frame += 1
        if frame in wanted and len(pkt) >= 2:
            hlen = int.from_bytes(pkt[0:2], "little")
            out[frame] = pkt[hlen:]

    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):  # 旧 pcap 格式
        pos = 24
        while pos + 16 <= len(data):
            incl = int.from_bytes(data[pos + 8:pos + 12], "little")
            take(data[pos + 16:pos + 16 + incl])
            pos += 16 + incl
        return out
    pos = 0  # pcapng（只支持小端，Windows 上就是这种）
    while pos + 12 <= len(data):
        btype = int.from_bytes(data[pos:pos + 4], "little")
        blen = int.from_bytes(data[pos + 4:pos + 8], "little")
        if blen < 12:
            break
        if btype == 6:  # Enhanced Packet Block
            cap = int.from_bytes(data[pos + 20:pos + 24], "little")
            take(data[pos + 28:pos + 28 + cap])
        elif btype == 3:  # Simple Packet Block
            take(data[pos + 12:pos + blen - 4])
        pos += blen
    return out


def run_tshark(tshark, pcap, fields):
    cmd = [tshark, "-r", str(pcap), "-T", "fields", "-E", "header=y",
           "-E", "separator=\t", "-E", "occurrence=f"]
    for f in fields:
        cmd += ["-e", f]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        sys.exit("tshark 出错：\n" + res.stderr)
    lines = res.stdout.splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, ln.split("\t"))) for ln in lines[1:]]


def fill_missing_payloads(pcap, packets):
    """tshark 没给出数据、但包里明明有数据的帧，从原始文件里补上。"""
    missing = {}
    for p in packets:
        if any(clean_hex(p.get(f)) for f in PAYLOAD_FIELDS):
            continue
        n = to_int(p.get("usb.data_len")) or 0
        if n > 0 and to_int(p.get("usb.transfer_type")) in (1, 2, 3):
            missing[int(p["frame.number"])] = p
    if not missing:
        return
    raw = raw_payloads(pcap, set(missing))
    for frame, p in missing.items():
        payload = raw.get(frame, b"")
        n = to_int(p.get("usb.data_len")) or 0
        # 控制传输的 setup 包里，数据前面还有 8 字节 setup，本身已被解析，跳过
        if to_int(p.get("usb.control_stage")) == 0:
            payload = payload[8:]
        else:
            payload = payload[:n]
        if payload:
            p["usb.capdata"] = payload.hex()


def parse(packets):
    """把 tshark 的原始字段整理成统一格式的行。"""
    setup_by_frame = {}
    last_setup_by_dev = {}
    rows, descriptors = [], defaultdict(set)
    for p in packets:
        frame = int(p["frame.number"])
        src, dst = p.get("usb.src", ""), p.get("usb.dst", "")
        out = src == "host"
        addr = dst if out else src
        parts = addr.split(".")
        device = ".".join(parts[:2]) if len(parts) >= 2 else addr
        ep = parts[2] if len(parts) >= 3 else ""

        vid, pid = to_int(p.get("usb.idVendor")), to_int(p.get("usb.idProduct"))
        if vid is not None and pid is not None:
            descriptors[device].add(f"{vid:04X}:{pid:04X}")

        breq = to_int(p.get("usbhid.setup.bRequest"))
        if breq is None:
            breq = to_int(p.get("usb.setup.bRequest"))
        rtype = to_int(p.get("usbhid.setup.ReportType"))
        rid = to_int(p.get("usbhid.setup.ReportID"))
        wvalue = to_int(p.get("usb.setup.wValue"))
        if rtype is None and wvalue is not None:
            rtype, rid = wvalue >> 8, wvalue & 0xFF
        iface = to_int(p.get("usbhid.setup.wIndex"))
        if iface is None:
            iface = to_int(p.get("usb.setup.wIndex"))
        if breq is not None:
            setup = {"request": HID_REQ.get(breq, f"0x{breq:02X}"),
                     "report_type": REPORT_TYPE.get(rtype, "" if rtype is None else str(rtype)),
                     "report_id": "" if rid is None else rid,
                     "interface": "" if iface is None else iface}
            setup_by_frame[frame] = setup
            last_setup_by_dev[device] = setup
        else:
            setup = setup_by_frame.get(to_int(p.get("usb.request_in")))
            ttype = to_int(p.get("usb.transfer_type"))
            # 控制传输的数据阶段（stage=1）和它前面的 setup 是同一次请求
            if setup is None and ttype == 2 and to_int(p.get("usb.control_stage")) == 1:
                setup = last_setup_by_dev.get(device)

        payload = ""
        for f in PAYLOAD_FIELDS:
            payload = clean_hex(p.get(f))
            if payload:
                break
        if not payload:
            continue
        ttype = to_int(p.get("usb.transfer_type"))
        s = setup if ttype == 2 else None
        rows.append({
            "frame": frame,
            "time": p.get("frame.time_relative", ""),
            "device": device,
            "dir": "OUT" if out else "IN",
            "ep": ep,
            "transfer": TRANSFER.get(ttype, str(ttype)),
            "request": s["request"] if s else "",
            "report_type": s["report_type"] if s else "",
            "report_id": s["report_id"] if s else "",
            "interface": s["interface"] if s else "",
            "length": len(payload) // 2,
            "hex": payload,
        })
    return rows, descriptors


def spaced(h):
    """每个字节空格隔开；末尾一长串 00 折叠起来，方便看。"""
    stripped = h.rstrip("0")
    if len(stripped) % 2:
        stripped += "0"
    tail = (len(h) - len(stripped)) // 2
    text = " ".join(stripped[i:i + 2] for i in range(0, len(stripped), 2))
    return text + (f" …（后面 {tail} 个 00）" if tail > 4 else " 00" * tail)


def summarize(rows, descriptors, device, find):
    out = []
    devs = Counter(r["device"] for r in rows)
    if device is None:
        out.append("抓包里有数据的设备地址（用 --device 指定其中一个）：")
        for d, n in devs.most_common():
            ids = ", ".join(sorted(descriptors.get(d, []))) or "未抓到描述符"
            out.append(f"  {d:<8} {n:>6} 个数据包   VID:PID = {ids}")
        out.append("\n提示：如果 VID:PID 显示'未抓到描述符'，可以在抓包开始后重新插拔接收器，"
                   "或在 USBPcap 选项里勾选注入已连接设备描述符（如果你的版本有这个选项）。")
        return "\n".join(out)

    sel = [r for r in rows if r["device"] == device]
    out.append(f"设备 {device}  VID:PID = {', '.join(sorted(descriptors.get(device, []))) or '未知'}")
    out.append(f"数据包：{len(sel)}（主机发出 {sum(r['dir'] == 'OUT' for r in sel)}，"
               f"设备发回 {sum(r['dir'] == 'IN' for r in sel)}）\n")

    # 主机发出的报文分组，并找每条之后 1 秒内同设备的第一个回复
    groups = OrderedDict()
    for i, r in enumerate(sel):
        if r["dir"] != "OUT":
            continue
        key = (r["transfer"], r["request"], r["report_type"], r["report_id"], r["interface"], r["hex"])
        g = groups.setdefault(key, {"frames": [], "replies": Counter(), "reply_frames": {}})
        g["frames"].append(r["frame"])
        t0 = float(r["time"] or 0)
        for nxt in sel[i + 1:]:
            if float(nxt["time"] or 0) - t0 > 1.0:
                break
            if nxt["dir"] == "IN":
                g["replies"][nxt["hex"]] += 1
                g["reply_frames"].setdefault(nxt["hex"], []).append(nxt["frame"])
                break

    out.append("=== 主机发出的报文（按出现次数排序）===")
    out.append("周期性、重复很多次、内容不变的报文，最可能是官方软件定时读取状态。\n")
    for key, g in sorted(groups.items(), key=lambda kv: -len(kv[1]["frames"])):
        transfer, req, rtype, rid, iface, h = key
        out.append(f"[{len(g['frames'])} 次] {transfer} {req} {rtype} ReportID={rid} 接口={iface}")
        out.append(f"    发送：{spaced(h)}")
        out.append(f"    帧号：{g['frames'][:10]}{' …' if len(g['frames']) > 10 else ''}")
        for rh, n in g["replies"].most_common(3):
            out.append(f"    回复[{n} 次]：{spaced(rh)}")
            out.append(f"        回复帧号：{g['reply_frames'][rh][:10]}")
        out.append("")

    if find is not None:
        out.append(f"=== 在设备回复里查找电量值 {find} ===")
        targets = {find: "百分比", round(find * 255 / 100): "0-255 刻度"}
        hits = Counter()
        examples = {}
        for r in sel:
            if r["dir"] != "IN":
                continue
            b = bytes.fromhex(r["hex"])
            for off, val in enumerate(b):
                if val in targets:
                    key = (r["hex"][:8], off, targets[val])
                    hits[key] += 1
                    examples.setdefault(key, r["frame"])
        if not hits:
            out.append("没有找到。可能电量用别的方式编码，或者这次抓包没包含电量回复。")
        for (prefix, off, scale), n in hits.most_common(30):
            out.append(f"  回复开头 {spaced(prefix):<12} 第 {off} 字节（从 0 数）= {find}（{scale}）"
                       f"  出现 {n} 次，例如第 {examples[(prefix, off, scale)]} 帧")
        out.append("\n注意：如果命中好几个位置，换一个电量再抓一次，两次都对得上的位置才是电量。")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="解析 USB 抓包，查找 HID 报文")
    ap.add_argument("pcap")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--device", help="设备地址，如 1.5")
    ap.add_argument("--find", type=int, help="官方软件当时显示的电量百分比")
    ap.add_argument("--tshark", help="tshark.exe 的完整路径（自动找不到时用）")
    args = ap.parse_args()

    pcap = Path(args.pcap)
    if not pcap.exists():
        sys.exit(f"找不到文件：{pcap}")
    tshark = find_tshark(args.tshark)
    packets = run_tshark(tshark, pcap, available_fields(tshark))
    fill_missing_payloads(pcap, packets)
    rows, descriptors = parse(packets)

    csv_path = pcap.with_name(pcap.stem + ".extracted.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    text = summarize(rows, descriptors, None if args.list_devices else args.device, args.find)
    if not args.list_devices and args.device:
        (pcap.with_name(pcap.stem + ".summary.txt")).write_text(text, encoding="utf-8")
    print(text)
    print(f"\n已写入：{csv_path.name}")


if __name__ == "__main__":
    main()

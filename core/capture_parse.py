"""读 Wireshark + USBPcap 存下来的抓包文件（.pcapng / .pcap），整理成一行一个数据包。

不调用 tshark，也不需要装 Wireshark：抓包格式是公开的，直接按格式读。
只读文件，不和任何设备通信。

格式来源（只用公开文档，代码自己写）：
- USBPcap 抓包格式 https://desowin.org/usbpcap/captureformat.html
  每个包开头是 USBPCAP_BUFFER_PACKET_HEADER（27 字节，pack(1)）：
  headerLen(2) irpId(8) status(4) function(2) info(1) bus(2) device(2) endpoint(1) transfer(1) dataLength(4)，
  控制传输后面多 1 字节 stage。info 最低位 1 = 设备发往主机。transfer：0 同步 1 中断 2 控制 3 批量。
  USBPcap 1.5 以后控制传输只有两个包：SETUP（8 字节 setup + 主机要发的数据）和 COMPLETE（设备回的数据）。
- pcapng 文件结构（IETF draft-ietf-opsawg-pcapng）：Enhanced Packet Block = 类型 6，Simple Packet Block = 类型 3。
- USB 标准请求和 HID 类请求的编号（USB 2.0 规范第 9 章、HID 1.11 规范 7.2 节）。

输出的行和 tools/extract_reports.py 生成的 .extracted.csv 列一样，所以抓包证据能用同一套核对代码（core/config.py）。
"""

from pathlib import Path
from .i18n import tr

CSV_COLUMNS = ["frame", "time", "device", "dir", "ep", "transfer", "request",
               "report_type", "report_id", "interface", "length", "hex"]
TRANSFER = {0: "ISO", 1: "INT", 2: "CTRL", 3: "BULK"}
HID_REQ = {0x01: "GET_REPORT", 0x09: "SET_REPORT", 0x02: "GET_IDLE", 0x0A: "SET_IDLE",
           0x03: "GET_PROTOCOL", 0x0B: "SET_PROTOCOL", 0x06: "GET_DESCRIPTOR"}
REPORT_TYPE = {1: "Input", 2: "Output", 3: "Feature"}
LINKTYPE_USBPCAP = 249
MAX_FILE = 1024 * 1024 * 1024     # 1 GB，再大就是抓太久了


class CaptureError(Exception):
    pass


def _packets(data):
    """逐个给出 (帧号, 时间秒, 链路类型, 包内容)。帧号从 1 开始，和 Wireshark 显示的一致。"""
    if len(data) < 24:
        raise CaptureError(tr("文件太小，不是抓包文件", "The file is too small to be a capture"))
    magic = data[:4]
    frame = 0
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):     # 旧 pcap，小端
        nano = magic == b"\x4d\x3c\xb2\xa1"
        link = int.from_bytes(data[20:24], "little")
        pos = 24
        while pos + 16 <= len(data):
            sec = int.from_bytes(data[pos:pos + 4], "little")
            frac = int.from_bytes(data[pos + 4:pos + 8], "little")
            incl = int.from_bytes(data[pos + 8:pos + 12], "little")
            frame += 1
            yield frame, sec + frac / (1e9 if nano else 1e6), link, data[pos + 16:pos + 16 + incl]
            pos += 16 + incl
        return
    if magic != b"\x0a\x0d\x0d\x0a":
        raise CaptureError(tr("不是 pcapng / pcap 文件（在 Wireshark 里用“文件 → 另存为”存成 pcapng）",
                              "Not a pcapng / pcap file (in Wireshark use File → Save As and choose pcapng)"))
    if data[8:12] != b"\x4d\x3c\x2b\x1a":
        raise CaptureError(tr("这个 pcapng 文件是大端格式，暂不支持", "Big-endian pcapng files aren't supported"))
    links, resolution = [], []
    pos = 0
    while pos + 12 <= len(data):
        btype = int.from_bytes(data[pos:pos + 4], "little")
        blen = int.from_bytes(data[pos + 4:pos + 8], "little")
        if blen < 12 or pos + blen > len(data):
            break
        body = data[pos + 8:pos + blen - 4]
        if btype == 0x0A0D0D0A:                     # 新的一段，接口编号重新开始
            links, resolution = [], []
        elif btype == 1:                            # 接口描述：链路类型 + 时间精度
            links.append(int.from_bytes(body[0:2], "little"))
            resolution.append(_ts_resolution(body[8:]))
        elif btype == 6:                            # Enhanced Packet Block
            iface = int.from_bytes(body[0:4], "little")
            ts = (int.from_bytes(body[4:8], "little") << 32) | int.from_bytes(body[8:12], "little")
            cap = int.from_bytes(body[12:16], "little")
            frame += 1
            link = links[iface] if iface < len(links) else None
            unit = resolution[iface] if iface < len(resolution) else 1e-6
            yield frame, ts * unit, link, body[20:20 + cap]
        elif btype == 3:                            # Simple Packet Block
            frame += 1
            yield frame, 0.0, links[0] if links else None, body[4:]
        pos += blen


def _ts_resolution(options):
    """接口描述里的 if_tsresol 选项（代码 9）；没写就是微秒。"""
    pos = 0
    while pos + 4 <= len(options):
        code = int.from_bytes(options[pos:pos + 2], "little")
        length = int.from_bytes(options[pos + 2:pos + 4], "little")
        if code == 0:
            break
        if code == 9 and length >= 1:
            v = options[pos + 4]
            return 2.0 ** -(v & 0x7F) if v & 0x80 else 10.0 ** -v
        pos += 4 + ((length + 3) & ~3)
    return 1e-6


def parse_bytes(data):
    """返回 (行列表, {设备地址: {"VID:PID", ...}})。设备地址写成 "总线.地址"，例如 "1.5"，和 Wireshark 一样。"""
    rows, descriptors = [], {}
    setups = {}             # irpId → setup（SETUP 包和对应的 COMPLETE 包 irpId 相同）
    last_setup = {}         # 设备 → 最近一个 setup（旧版 USBPcap 的 DATA 包用）
    t0 = None
    usb_seen = False
    for frame, ts, link, pkt in _packets(data):
        if link not in (LINKTYPE_USBPCAP, None) or len(pkt) < 27:
            continue
        hlen = int.from_bytes(pkt[0:2], "little")
        if hlen < 27 or hlen > len(pkt):
            continue
        usb_seen = True
        irp = pkt[2:10]
        to_host = bool(pkt[16] & 1)
        bus = int.from_bytes(pkt[17:19], "little")
        dev = int.from_bytes(pkt[19:21], "little")
        ep = pkt[21]
        transfer = pkt[22]
        dlen = int.from_bytes(pkt[23:27], "little")
        payload = pkt[hlen:hlen + dlen]
        device = f"{bus}.{dev}"
        t0 = ts if t0 is None else t0
        base = {"frame": frame, "time": f"{ts - t0:.6f}", "device": device,
                "ep": f"{ep & 0x0F}", "transfer": TRANSFER.get(transfer, str(transfer)),
                "request": "", "report_type": "", "report_id": "", "interface": ""}

        if transfer == 2:
            stage = pkt[27] if hlen >= 28 else None
            setup = None
            if stage == 0 and not to_host and len(payload) >= 8:
                setup = _setup(payload[:8])
                setups[irp] = last_setup[device] = setup
                payload = payload[8:]                   # setup 后面是主机要发的数据（SET_REPORT 的内容）
                direction = "OUT"
            else:
                setup = setups.get(irp) or (last_setup.get(device) if stage == 1 else None)
                direction = "IN" if to_host else "OUT"
            if setup and setup["bRequest"] == 0x06 and setup["type"] == 0 and to_host \
                    and setup["wValue"] >> 8 == 1 and len(payload) >= 12 and payload[1] == 1:
                vid = int.from_bytes(payload[8:10], "little")
                pid = int.from_bytes(payload[10:12], "little")
                descriptors.setdefault(device, set()).add(f"{vid:04X}:{pid:04X}")
            if not payload:
                continue
            if setup and setup["type"] == 1:            # HID 类请求
                base.update(request=HID_REQ.get(setup["bRequest"], f"0x{setup['bRequest']:02X}"),
                            report_type=REPORT_TYPE.get(setup["wValue"] >> 8, str(setup["wValue"] >> 8)),
                            report_id=setup["wValue"] & 0xFF, interface=setup["wIndex"])
            elif setup:
                base.update(request=HID_REQ.get(setup["bRequest"], f"0x{setup['bRequest']:02X}"),
                            interface=setup["wIndex"])
        else:
            if not payload:
                continue
            # 中断 / 批量：主机发出的包带数据就是 OUT；设备回来的（完成的 IN 请求）带数据就是 IN
            direction = "IN" if (ep & 0x80) else "OUT"
            if (direction == "IN") != to_host:
                continue
        rows.append(dict(base, dir=direction, length=len(payload), hex=payload.hex()))
    if not usb_seen:
        raise CaptureError(tr("这个文件里没有 USB 数据包。抓包时要选 USBPcap 开头的接口",
                              "No USB packets in this file. Capture on an interface whose name starts with USBPcap"))
    return rows, descriptors


def _setup(b):
    return {"bmRequestType": b[0], "type": (b[0] >> 5) & 3, "bRequest": b[1],
            "wValue": int.from_bytes(b[2:4], "little"), "wIndex": int.from_bytes(b[4:6], "little"),
            "wLength": int.from_bytes(b[6:8], "little")}


def parse_file(path):
    path = Path(path)
    if not path.is_file():
        raise CaptureError(tr(f"找不到文件：{path}", f"File not found: {path}"))
    if path.stat().st_size > MAX_FILE:
        raise CaptureError(tr("文件超过 1 GB，抓的时间太长了。只抓打开官方驱动、看到电量的那一两分钟就够",
                              "The file is over 1 GB. Only capture the minute or two while the driver opens and shows the battery"))
    return parse_bytes(path.read_bytes())

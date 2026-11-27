"""读取在 HID 报告描述符里"自己声明了电量"的设备（HID 标准，不用逐个适配）。

依据：USB HID Usage Tables 规范，Generic Device Controls 用法页（0x06）里的
Battery Strength（0x20）。设备在描述符里声明了这个字段，就说明它支持用标准的
GET_REPORT 读出电量。我们只读设备自己声明的那个报告，不发任何别的东西。
（krisgfx9/Wireless-Device-Battery-Monitor 也有同样的"通用 HID"思路；代码是自己写的。）

步骤：
1. 枚举 HID 集合（跳过禁止列表、跳过 devices.json 已经配置过的设备）。
2. 读每个集合的报告描述符（Windows 从系统缓存重建，不和设备通信），找 Battery Strength 字段。
3. 只对找到这个字段的集合，按描述符里写的报告类型和 Report ID 发一次 GET_REPORT。
"""

from .config import is_denied
from .i18n import tr

BATTERY_PAGE, BATTERY_USAGE = 0x06, 0x20

try:
    import hid
except ImportError:
    hid = None


def _signed(value, size):
    bits = size * 8
    return value - (1 << bits) if size and value >= 1 << (bits - 1) else value


def parse_fields(descriptor):
    """解析报告描述符，返回所有"变量型"字段：
    [{type, report_id, page, usage, offset(位), size(位), lmin, lmax}]，以及每个报告的总位数。"""
    d = bytes(descriptor)
    g = {"page": 0, "lmin": 0, "lmax": 0, "size": 0, "count": 0, "rid": 0}
    stack, usages, umin, fields = [], [], None, []
    offsets = {}  # (type, rid) -> 已经用掉的位数
    i = 0
    while i < len(d):
        b = d[i]
        if b == 0xFE:  # 长条目
            i += 3 + (d[i + 1] if i + 1 < len(d) else 0)
            continue
        n = (0, 1, 2, 4)[b & 3]
        raw = int.from_bytes(d[i + 1:i + 1 + n], "little")
        kind, tag = (b >> 2) & 3, b >> 4
        i += 1 + n
        if kind == 1:  # 全局条目
            if tag == 0x0:
                g["page"] = raw
            elif tag == 0x1:
                g["lmin"] = _signed(raw, n)
            elif tag == 0x2:
                g["lmax"] = _signed(raw, n) if g["lmin"] < 0 else raw
            elif tag == 0x7:
                g["size"] = raw
            elif tag == 0x8:
                g["rid"] = raw
            elif tag == 0x9:
                g["count"] = raw
            elif tag == 0xA:
                stack.append(dict(g))
            elif tag == 0xB and stack:
                g = stack.pop()
        elif kind == 2:  # 局部条目
            if tag == 0x0:
                usages.append(raw if n == 4 else (g["page"] << 16) | raw)
            elif tag == 0x1:
                umin = raw if n == 4 else (g["page"] << 16) | raw
            elif tag == 0x2 and umin is not None:
                umax = raw if n == 4 else (g["page"] << 16) | raw
                usages.extend(range(umin, min(umax, umin + 256) + 1))
                umin = None
        elif kind == 0:  # 主条目
            rtype = {0x8: "input", 0x9: "output", 0xB: "feature"}.get(tag)
            if rtype:
                key = (rtype, g["rid"])
                start = offsets.get(key, 0)
                variable = bool(raw & 0x02)
                constant = bool(raw & 0x01)
                for k in range(g["count"]):
                    if variable and not constant and usages:
                        u = usages[min(k, len(usages) - 1)]
                        fields.append({"type": rtype, "report_id": g["rid"], "page": u >> 16,
                                       "usage": u & 0xFFFF, "offset": start + k * g["size"],
                                       "size": g["size"], "lmin": g["lmin"], "lmax": g["lmax"]})
                offsets[key] = start + g["count"] * g["size"]
            usages, umin = [], None  # 主条目之后清空局部条目
    return fields, offsets


def battery_fields(descriptor):
    fields, offsets = parse_fields(descriptor)
    found = []
    for f in fields:
        if (f["page"], f["usage"]) == (BATTERY_PAGE, BATTERY_USAGE) and f["type"] in ("input", "feature"):
            f = dict(f)
            f["report_bytes"] = (offsets[(f["type"], f["report_id"])] + 7) // 8
            found.append(f)
    return found


def value_to_percent(payload, f):
    """payload：不含 Report ID 的报告数据。"""
    raw = int.from_bytes(bytes(payload), "little") >> f["offset"] & ((1 << f["size"]) - 1)
    if f["lmin"] < 0 and raw >= 1 << (f["size"] - 1):
        raw -= 1 << f["size"]
    lo, hi = f["lmin"], f["lmax"]
    if hi <= lo:
        lo, hi = 0, 100
    pct = round((raw - lo) * 100 / (hi - lo))
    return pct if 0 <= pct <= 100 else None


def scan(skip_vidpid):
    """找出声明了电量字段的 HID 集合。只读描述符。返回 [{id, name, path, field}]。"""
    if hid is None:
        return []
    found, seen = [], set()
    for info in hid.enumerate():
        vid, pid = f"{info['vendor_id']:04X}", f"{info['product_id']:04X}"
        if is_denied(vid, pid) or (vid, pid) in skip_vidpid or info["path"] in seen:
            continue
        seen.add(info["path"])
        h = hid.device()
        try:
            h.open_path(info["path"])
            fields = battery_fields(h.get_report_descriptor())
        except Exception:
            continue  # 键盘、鼠标等系统独占的集合打不开，正常
        finally:
            try:
                h.close()
            except Exception:
                pass
        if fields:
            name = (info.get("product_string") or "").strip() or tr(f"HID 设备 {vid}:{pid}", f"HID device {vid}:{pid}")
            kind = {2: "mouse", 6: "keyboard", 4: "gamepad", 5: "gamepad"}.get(
                info.get("usage") if info.get("usage_page") == 1 else None, "device")
            found.append({"id": f"hid:{vid}:{pid}:{info.get('interface_number')}:"
                                f"{info.get('usage_page', 0):04X}:{info.get('usage', 0):04X}",
                          "name": name, "kind": kind, "vid": vid, "pid": pid, "path": info["path"], "field": fields[0]})
    return found


def read(dev):
    """按描述符读一次电量。返回百分比或 None。"""
    f = dev["field"]
    h = hid.device()
    try:
        h.open_path(dev["path"])
        length = f["report_bytes"] + 1  # 第一个字节是 Report ID（没有 ID 时为 0）
        if f["type"] == "feature":
            data = h.get_feature_report(f["report_id"], length)
        else:
            data = h.get_input_report(f["report_id"], length)
        data = bytes(data)
        if len(data) < 2:
            return None
        return value_to_percent(data[1:], f)
    except Exception:
        return None
    finally:
        h.close()

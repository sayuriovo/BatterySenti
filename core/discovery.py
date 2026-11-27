"""Passive descriptor diagnostics for unknown devices. Never sends vendor reports."""
import hashlib
import json
import time

from .config import DENY_LIST
from .paths import LOG_DIR


def snapshot():
    import hid
    from .hid_standard import battery_fields
    from .hidutil import report_lengths
    rows = []
    for info in hid.enumerate():
        vid, pid = f"{info['vendor_id']:04X}", f"{info['product_id']:04X}"
        row = {"vid": vid, "pid": pid, "product": info.get("product_string") or "",
               "interface": info.get("interface_number"), "usage_page": f"{info.get('usage_page', 0):04X}",
               "usage": f"{info.get('usage', 0):04X}"}
        rows.append(row)
        if (vid, pid) in DENY_LIST:
            row["status"] = "禁止列表：未打开设备"
            continue
        # Inspect vendor collections, or collections that could expose a standard
        # battery field. Opening with hidapi reads cached descriptors only here.
        if info.get("usage_page", 0) in (1, 7):
            row["status"] = "系统输入集合：未打开设备"
            continue
        handle = hid.device()
        try:
            handle.open_path(info["path"])
            descriptor = bytes(handle.get_report_descriptor())
            if len(descriptor) > 8192:
                raise ValueError("描述符过长")
            row["descriptor_sha256"] = hashlib.sha256(descriptor).hexdigest()
            row["descriptor_hex"] = descriptor.hex()
            row["reports"] = {f"{kind}:{rid:02X}": length for (kind, rid), length in report_lengths(descriptor).items()}
            row["standard_battery"] = battery_fields(descriptor)
            row["status"] = "仅检查描述符；未发送读取命令"
        except Exception as error:
            row["status"] = type(error).__name__  # avoid HID paths in exception strings
        finally:
            try:
                handle.close()
            except Exception:
                pass
    return {"schema": 1, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": "不含序列号、HID 路径或输入数据；描述符相似不等于协议兼容。", "collections": rows}


def save_snapshot():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / "device_fingerprints.json"
    path.write_text(json.dumps(snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path

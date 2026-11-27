"""读取 protocol/devices.json，检查每个设备的读取报文有没有写明来源。

本模块对 protocol/devices.json 的限制（不描述独立品牌驱动的报文序列）：
1. 禁止列表里的设备永远不读。
2. 只给 VID/PID/UsagePage/Usage 完全对上的设备发报文。
3. 每个设备只发 devices.json 里写好的那一条读取报文。

来源（sources）至少写一条，两种都可以：
- {"type": "capture", "capture": "captures/...pcapng", "request_frame": 12, "response_frame": 15}
  引用抓包时，程序会核对那一帧的字节，对不上就不发（防止抄错字节）。
- {"type": "reference", "url": "开源项目链接", "note": "参考了什么思路"}
  只参考思路，不复制代码。

"""

import csv
import json
from pathlib import Path

from .paths import DATA_ROOT, RES_ROOT  # noqa: F401  （DATA_ROOT 给别的模块用）

PROJECT_ROOT = RES_ROOT   # 只读资源的位置；打包后是 exe 的 _internal 文件夹
DEVICES_FILE = PROJECT_ROOT / "protocol" / "devices.json"
CAPTURES_DIR = PROJECT_ROOT / "captures"

# 绝对不碰的设备 (VID, PID)。注意 373B 这个 VID 同时属于
# NOTHING 键盘和 Compx 鼠标接收器，所以必须按 VID+PID 精确判断。
DENY_LIST = {
    ("373B", "12AE"): "NOTHING 68 键盘（有线）",
    ("35D8", "012E"): "水月雨 MM3A 音响（有线）",
    ("0B05", "19AF"): "华硕 AURA",
}


class ConfigError(Exception):
    pass


def norm_hex(text):
    """把 'aa bb:cc' 之类的写法统一成 'aabbcc'。"""
    return "".join(ch for ch in str(text).lower() if ch in "0123456789abcdef")


def norm_id(text):
    return f"{int(str(text), 16):04X}"


def is_denied(vid, pid):
    return (norm_id(vid), norm_id(pid)) in DENY_LIST


def _load_extracted(capture_rel, base=PROJECT_ROOT):
    """读取抓包文件旁边的 .extracted.csv（由 tools/extract_reports.py 生成）。
    base：项目根目录；社区设备库的定义用它自己下载目录作为根目录。"""
    pcap = (Path(base) / capture_rel).resolve()
    if (Path(base) / "captures").resolve() not in pcap.parents:
        raise ConfigError(f"抓包文件必须放在 captures/ 里：{capture_rel}")
    csv_path = pcap.with_name(pcap.stem + ".extracted.csv")
    # 只核对 .extracted.csv 里的字节。原始 .pcapng 很大，发给别人的压缩包里通常不带，
    # 只要解析结果在，就能核对报文有没有抄错。
    if not csv_path.exists():
        if pcap.exists():
            raise ConfigError(f"还没解析这个抓包：{csv_path.name}（先运行 tools/extract_reports.py）")
        raise ConfigError(f"找不到抓包解析结果：{csv_path.name}")
    with open(csv_path, newline="", encoding="utf-8") as f:
        return {int(row["frame"]): row for row in csv.DictReader(f)}


def _check_capture(src, req_hex, match_hex, base=PROJECT_ROOT):
    rows = _load_extracted(src["capture"], base)
    r = rows.get(int(src["request_frame"]))
    if r is None or r["dir"] != "OUT" or norm_hex(r["hex"]) != req_hex:
        raise ConfigError(f"{src['capture']} 第 {src['request_frame']} 帧和 request.hex 对不上")
    if src.get("response_frame") is not None:
        a = rows.get(int(src["response_frame"]))
        if a is None or a["dir"] != "IN" or not norm_hex(a["hex"]).startswith(match_hex):
            raise ConfigError(f"{src['capture']} 第 {src['response_frame']} 帧和 response.match_prefix 对不上")


def _check_battery_read(dev, base=PROJECT_ROOT, require_capture=False):
    br = dev["battery_read"]
    req, resp = br["request"], br["response"]
    req_hex = norm_hex(req["hex"])
    match_hex = norm_hex(resp.get("match_prefix", ""))
    if not req_hex:
        raise ConfigError("request.hex 是空的")
    if req["method"] not in ("feature", "output"):
        raise ConfigError("request.method 只能是 feature 或 output")
    if resp["method"] not in ("feature", "input"):
        raise ConfigError("response.method 只能是 feature 或 input")
    if len(match_hex) < 2:
        raise ConfigError("response.match_prefix 至少 1 个字节，用来确认收到的是电量回复")
    sources = br.get("sources") or []
    if not sources:
        raise ConfigError("sources 里至少写一条来源（抓包或开源项目链接）")
    captures = 0
    for src in sources:
        kind = src.get("type", "capture" if "capture" in src else "reference")
        if kind == "capture":
            _check_capture(src, req_hex, match_hex, base)
            captures += 1
        elif not src.get("url"):
            raise ConfigError("reference 类型的来源要写 url")
    if require_capture and not captures:
        raise ConfigError("社区设备库的定义必须附带抓包证据，只有链接不算")
    ch = br.get("charging_read")
    if ch:
        # 读充电状态的第二条报文：和电量那条一样，必须是只读的 feature / output 报文，并且有抓包证据逐字节核对
        creq, cresp = ch["request"], ch["response"]
        if creq["method"] not in ("feature", "output") or cresp["method"] not in ("feature", "input"):
            raise ConfigError("charging_read 的 method 不对")
        chex, cmatch = norm_hex(creq["hex"]), norm_hex(cresp.get("match_prefix", ""))
        if not chex or len(cmatch) < 2 or "offset" not in cresp or not cresp.get("values"):
            raise ConfigError("charging_read 缺少 hex / match_prefix / offset / values")
        csrc = [x for x in ch.get("sources") or [] if x.get("type", "capture") == "capture"]
        if not csrc:
            raise ConfigError("charging_read 必须附带抓包证据")
        for src in csrc:
            _check_capture(src, chex, cmatch, base)


def check_device(dev, base=PROJECT_ROOT, require_capture=False):
    """规范化 VID/PID，并检查读取报文。返回带 ready / problem 字段的新字典。"""
    dev = dict(dev)
    dev["vid"], dev["pid"] = norm_id(dev["vid"]), norm_id(dev["pid"])
    dev["ready"], dev["problem"] = False, None
    if is_denied(dev["vid"], dev["pid"]):
        dev["problem"] = "在禁止列表里"
    elif not dev.get("battery_read"):
        dev["problem"] = "还没有填写读取报文"
    else:
        try:
            _check_battery_read(dev, base, require_capture)
            dev["ready"] = True
        except (ConfigError, KeyError, ValueError, TypeError) as e:
            dev["problem"] = f"报文检查失败：{e}"
    return dev


def load_devices():
    """返回 (全局设置, 设备列表)。每个设备多一个 'ready' 和 'problem' 字段。"""
    with open(DEVICES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    devices = [check_device(dev) for dev in data["devices"]]
    settings = {
        "poll_seconds": max(30, int(data.get("poll_seconds", 300))),
        "low_battery_percent": int(data.get("low_battery_percent", 20)),
        "taskbar_widget": bool(data.get("taskbar_widget", True)),
    }
    return settings, devices

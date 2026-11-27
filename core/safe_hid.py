"""旧抓包配置的 HID 读取模块。品牌模块和 v19 扩展组件各自执行通信与校验。

- 只打开 VID/PID/usage_page/usage（以及 interface，如果填了）完全匹配的 HID 集合。
- 禁止列表里的设备直接拒绝。
- 只发送 devices.json 里写好的那一条读取报文，不接受任何其他字节。
- 读取失败不连续重试，等下一轮。

关于 Report ID（需要在你的电脑上实测确认）：
USB 抓包里，如果设备不用 Report ID（ID=0），数据开头没有 ID 字节；
但 hidapi 要求发送时第一个字节是 Report ID，所以 ID=0 时要在前面补一个 00，
用 get_feature_report 读回来时也会多一个 00，要去掉。
"""

import time

from .config import is_denied, norm_hex

MIN_GAP_SECONDS = 0.5

try:
    import hid  # pip 包名 hidapi
except ImportError:  # 方便在没装 hidapi 的环境里跑演示模式
    hid = None


def _collections(dev):
    """设备可以写一个集合（usage_page/usage），也可以写多个候选（collections）。"""
    if dev.get("collections"):
        return [(c["usage_page"].upper(), c["usage"].upper()) for c in dev["collections"]]
    return [(dev["usage_page"].upper(), dev["usage"].upper())]


def _matches(info, dev):
    if f"{info['vendor_id']:04X}" != dev["vid"] or f"{info['product_id']:04X}" != dev["pid"]:
        return False
    if dev.get("interface") is not None and info.get("interface_number") != dev["interface"]:
        return False
    page = f"{info.get('usage_page', 0):04X}"
    usage = f"{info.get('usage', 0):04X}"
    return (page, usage) in _collections(dev)


def report_ids(descriptor):
    """解析 HID 报告描述符，返回每种报告类型用到的 Report ID。
    只是读描述符（Windows 从系统缓存里重建），不和设备通信。"""
    found = {"input": set(), "output": set(), "feature": set()}
    cur, stack, i, d = 0, [], 0, list(descriptor)
    while i < len(d):
        b = d[i]
        if b == 0xFE:  # 长条目，跳过
            i += 3 + (d[i + 1] if i + 1 < len(d) else 0)
            continue
        size = (0, 1, 2, 4)[b & 3]
        value = int.from_bytes(bytes(d[i + 1:i + 1 + size]), "little")
        tag = b & 0xFC
        if tag == 0x84:
            cur = value
        elif tag == 0xA4:
            stack.append(cur)
        elif tag == 0xB4 and stack:
            cur = stack.pop()
        elif tag == 0x80:
            found["input"].add(cur)
        elif tag == 0x90:
            found["output"].add(cur)
        elif tag == 0xB0:
            found["feature"].add(cur)
        i += 1 + size
    return found


def find_paths(dev):
    """系统里这个设备所有候选集合的路径。"""
    if hid is None:
        raise RuntimeError("没有安装 hidapi（pip install hidapi）")
    paths = []
    for info in hid.enumerate(int(dev["vid"], 16), int(dev["pid"], 16)):
        if is_denied(f"{info['vendor_id']:04X}", f"{info['product_id']:04X}"):
            continue
        if _matches(info, dev):
            paths.append(info["path"])
    return paths


def is_present(dev):
    """接收器/设备有没有插在电脑上。只枚举，不打开，不通信。"""
    if hid is None or is_denied(dev["vid"], dev["pid"]):
        return False
    return bool(hid.enumerate(int(dev["vid"], 16), int(dev["pid"], 16)))


def find_path(dev, need=None):
    """need 形如 {"output": 2, "input": 2}：挑报告描述符里同时有这些 Report ID 的集合。
    读不到描述符时，退回第一个候选集合。找不到设备返回 None。"""
    paths = find_paths(dev)
    if not paths or not need:
        return paths[0] if paths else None
    for path in paths:
        h = hid.device()
        try:
            h.open_path(path)
            ids = report_ids(h.get_report_descriptor())
        except Exception:
            continue
        finally:
            h.close()
        if all(rid in ids[kind] for kind, rid in need.items()):
            return path
    return paths[0]


class SafeReader:
    def __init__(self, dev):
        if not dev.get("ready"):
            raise PermissionError(f"{dev['name']} 的读取报文没有通过检查，不允许通信")
        if is_denied(dev["vid"], dev["pid"]):
            raise PermissionError(f"{dev['name']} 在禁止列表里")
        self.dev = dev
        br = dev["battery_read"]
        self.req = br["request"]
        self.resp = br["response"]
        self.req_bytes = bytes.fromhex(norm_hex(self.req["hex"]))
        self.match = bytes.fromhex(norm_hex(self.resp["match_prefix"]))
        self.charge = br.get("charging_read")   # 可选：另一条读充电状态的报文（也要有抓包证据）
        self._last = 0.0
        self._path = None
        need = {}
        rid = int(self.req.get("report_id", 0))
        if rid:
            need["output" if self.req["method"] == "output" else "feature"] = rid
        rid = int(self.resp.get("report_id", 0))
        if rid and self.resp["method"] == "input":
            need["input"] = rid
        self._need = need

    def _wait_gap(self):
        gap = time.monotonic() - self._last
        if gap < MIN_GAP_SECONDS:
            time.sleep(MIN_GAP_SECONDS - gap)
        self._last = time.monotonic()

    def read_raw(self, req=None, resp=None):
        """发送读取报文（默认是读电量那一条），返回设备回复（和抓包里的格式一致）。没回复返回 None。"""
        req, resp = req or self.req, resp or self.resp
        req_bytes = bytes.fromhex(norm_hex(req["hex"]))
        match = bytes.fromhex(norm_hex(resp["match_prefix"]))
        if self._path not in find_paths(self.dev):
            self._path = find_path(self.dev, self._need)
        path = self._path
        if path is None:
            return None  # 设备没插 / 接收器没连上
        self._wait_gap()
        h = hid.device()
        h.open_path(path)
        try:
            req_id = int(req.get("report_id", 0))
            payload = req_bytes if req_id else b"\x00" + req_bytes
            if req["method"] == "feature":
                h.send_feature_report(list(payload))
            else:
                if h.write(list(payload)) < 0:
                    raise IOError("写入失败（可能选错了 HID 集合）")

            resp_id = int(resp.get("report_id", 0))
            length = int(resp["length"])
            if resp["method"] == "feature":
                # 设备可能还没准备好，或者还留着上一条命令的回复：最多再取 2 次
                for _ in range(3):
                    time.sleep(float(resp.get("delay_ms", 100)) / 1000)
                    data = bytes(h.get_feature_report(resp_id, length + 1))
                    if not resp_id and data[:1] == b"\x00":
                        data = data[1:]
                    if data.startswith(match):
                        return data
                return None
            # input：在超时时间内等待开头匹配的回复，其他报文忽略
            deadline = time.monotonic() + float(resp.get("timeout_ms", 500)) / 1000
            while time.monotonic() < deadline:
                left = max(1, int((deadline - time.monotonic()) * 1000))
                data = bytes(h.read(length + 1, left))
                if data.startswith(match):
                    return data
            return None
        finally:
            h.close()

    def read_percent(self):
        """返回 (电量百分比 或 None, 是否充电 或 None)。"""
        data = self.read_raw()
        if data is None:
            return None, None
        off = int(self.resp["battery_offset"])
        if off >= len(data):
            return None, None
        raw = data[off]
        scale = self.resp.get("battery_scale", "percent")
        if scale == "0-255":
            pct = round(raw * 100 / 255)
        elif str(scale).startswith("max:"):  # 例如 max:20 表示 0-20 级
            pct = round(raw * 100 / int(scale[4:]))
        else:
            pct = raw
        if not 0 <= pct <= 100:
            return None, None
        charging = None
        c = self.resp.get("charging")
        if c and c["offset"] < len(data):
            charging = data[c["offset"]] in [int(v, 16) for v in c["values"]]
        if charging is None and self.charge:
            try:
                extra = self.read_raw(self.charge["request"], self.charge["response"])
            except OSError:
                extra = None
            c = self.charge["response"]
            if extra is not None and c["offset"] < len(extra):
                charging = extra[c["offset"]] in [int(v, 16) for v in c["values"]]
        return pct, charging

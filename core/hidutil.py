"""各品牌模块共用的小工具：找设备集合、按报告描述符挑集合。只枚举和读描述符，不发数据。"""

import logging

from .config import is_denied

log = logging.getLogger("battery")

try:
    import hid
except ImportError:
    hid = None


def enumerate_vid(vid):
    """某个厂商 VID 下插着的所有 HID 集合，按 PID 分组：{"PID": [info, ...]}。"""
    if hid is None:
        return {}
    out = {}
    for info in hid.enumerate(int(vid, 16), 0):
        pid = f"{info['product_id']:04X}"
        if not is_denied(vid, pid):
            out.setdefault(pid, []).append(info)
    return out


def report_lengths(descriptor):
    """报告描述符里每个 (类型, Report ID) 的数据长度（字节，不含 Report ID）。"""
    from .hid_standard import parse_fields
    _, offsets = parse_fields(descriptor)
    return {key: (bits + 7) // 8 for key, bits in offsets.items()}


def pick(infos, interface=None, need=None, vendor_page=False):
    """从一组集合里挑路径，按优先顺序返回列表。
    interface：只要这个接口号；need：报告描述符里必须有的 Report ID，如 {"output": 8, "input": 8}；
    vendor_page：只要厂商自定义集合（UsagePage >= 0xFF00）。"""
    from .safe_hid import report_ids
    cands = [i for i in infos
             if (interface is None or i.get("interface_number") in (interface, -1))
             and (not vendor_page or i.get("usage_page", 0) >= 0xFF00)]
    if not need:
        return [i["path"] for i in cands]
    good, rest = [], []
    for info in cands:
        h = hid.device()
        try:
            h.open_path(info["path"])
            ids = report_ids(h.get_report_descriptor())
            ok = all(rid in ids[kind] for kind, rid in need.items())
        except Exception:
            ok = False
        finally:
            try:
                h.close()
            except Exception:
                pass
        (good if ok else rest).append(info["path"])
    return good + rest  # 描述符读不到时，其余集合作为后备


class Device:
    """自动识别出来的一个设备。子类实现 read() → (电量百分比 或 None, 是否充电 或 None)。"""

    kind = "mouse"

    def __init__(self, vid, pid, name, infos):
        self.vid, self.pid, self.name, self.infos = vid, pid, name, infos
        self.id = f"{type(self).__module__.split('.')[-1]}:{vid}:{pid}"
        self.good_path = None

    def paths(self):
        return [self.good_path] if self.good_path else self.candidate_paths()

    def candidate_paths(self):
        return [i["path"] for i in self.infos]

    def read(self):
        problems = []
        for path in self.paths():
            h = hid.device()
            try:
                h.open_path(path)
                result = self.query(h)
            except Exception as e:
                problems.append(str(e) or type(e).__name__)
                result = None
            finally:
                try:
                    h.close()
                except Exception:
                    pass
            if result is not None:
                self.good_path = path
                return result
        self.good_path = None
        if problems:
            log.warning("%s（%s:%s）读取失败：%s", self.name, self.vid, self.pid, "；".join(sorted(set(problems))))
        return None, None

    def query(self, h):
        raise NotImplementedError

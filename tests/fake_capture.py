"""测试用：按 USBPcap 格式生成假的 .pcapng 抓包文件（真实抓包里有别人的设备数据，不放进测试）。"""
import struct


def _block(btype, body):
    pad = (-len(body)) % 4
    total = 12 + len(body) + pad
    return struct.pack("<II", btype, total) + body + b"\0" * pad + struct.pack("<I", total)


def _header(irp, to_host, bus, dev, ep, transfer, payload, stage=None):
    hlen = 28 if transfer == 2 else 27
    h = struct.pack("<HQIHBHHBBI", hlen, irp, 0, 0, 1 if to_host else 0, bus, dev, ep, transfer, len(payload))
    if transfer == 2:
        h += bytes([stage])
    return h + payload


class Capture:
    def __init__(self, bus=1, dev=5):
        self.bus, self.dev = bus, dev
        self.packets = []       # (时间, 包)
        self.t = 0.0
        self.irp = 1

    def _add(self, pkt, dt=0.002):
        self.t += dt
        self.packets.append((self.t, pkt))
        return len(self.packets)        # 帧号

    def descriptor(self, vid, pid):
        setup = bytes([0x80, 0x06, 0x00, 0x01, 0, 0, 18, 0])
        desc = bytes([18, 1, 0, 2, 0, 0, 0, 64]) + struct.pack("<HH", vid, pid) + bytes([0, 1, 1, 2, 0, 1])
        self._ctrl(setup, b"", desc)

    def _ctrl(self, setup, out_data, in_data):
        irp = self.irp
        self.irp += 1
        f1 = self._add(_header(irp, False, self.bus, self.dev, 0, 2, setup + out_data, stage=0))
        f2 = self._add(_header(irp, True, self.bus, self.dev, 0x80, 2, in_data, stage=3))
        return f1, f2

    def set_feature(self, rid, data, iface=1):
        setup = bytes([0x21, 0x09, rid, 3]) + struct.pack("<HH", iface, len(data))
        return self._ctrl(setup, data, b"")[0]

    def get_feature(self, rid, data, iface=1):
        setup = bytes([0xA1, 0x01, rid, 3]) + struct.pack("<HH", iface, len(data))
        return self._ctrl(setup, b"", data)[1]

    def int_out(self, data, ep=0x02):
        irp = self.irp
        self.irp += 1
        return self._add(_header(irp, False, self.bus, self.dev, ep, 1, data))

    def int_in(self, data, ep=0x81):
        irp = self.irp
        self.irp += 1
        self._add(_header(irp, False, self.bus, self.dev, ep, 1, b""))
        return self._add(_header(irp, True, self.bus, self.dev, ep, 1, data))

    def other_device(self, data, dev=9):
        old = self.dev
        self.dev = dev
        f = self.int_in(data)
        self.dev = old
        return f

    def wait(self, seconds):
        self.t += seconds

    def pcapng(self):
        shb = _block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
        idb = _block(1, struct.pack("<HHI", 249, 0, 65535))
        out = shb + idb
        for t, pkt in self.packets:
            ts = int(t * 1e6)
            body = struct.pack("<IIIII", 0, ts >> 32, ts & 0xFFFFFFFF, len(pkt), len(pkt)) + pkt
            out += _block(6, body)
        return out

    def save(self, path):
        path.write_bytes(self.pcapng())
        return path


def feature_device(pct, level_scale=None, noise=True, vid=0x3554, pid=0xF517):
    """模拟一个"官方驱动打开时用 Feature 报告问电量"的鼠标：命令 0x0b 回电量，另有一条回计数器和设置。"""
    c = Capture()
    c.descriptor(vid, pid)
    value = round(pct * level_scale / 100) if level_scale else pct
    for i in range(3):
        c.set_feature(0x0e, bytes.fromhex("0ea50b0101") + bytes(59))
        c.get_feature(0x0e, bytes.fromhex("0ea50b0101") + bytes([value]) + bytes(58))
        c.set_feature(0x0e, bytes.fromhex("0ea5020101") + bytes(59))
        c.get_feature(0x0e, bytes.fromhex("0ea5020101") + bytes([i + 40, 3, 8]) + bytes(56))   # 计数器 + 档位
        if noise:
            c.int_in(bytes([0, i, 0xff, 0]), ep=0x81)          # 鼠标移动
            c.other_device(bytes([0, 0, 0x04, 0, 0, 0, 0, 0]))  # 同一个口上的键盘
        c.wait(0.5)
    return c


def output_device(pct, vid=0x1532, pid=0x0577):
    """模拟用输出报告问、用输入报告回的耳机（雷蛇那种）。"""
    c = Capture()
    c.descriptor(vid, pid)
    for _ in range(2):
        c.int_out(bytes.fromhex("0200600000000400008021") + bytes(53), ep=0x04)
        c.int_in(bytes.fromhex("020260000000050000802101") + bytes([0, pct]) + bytes(50), ep=0x84)
        c.wait(1.5)
    return c

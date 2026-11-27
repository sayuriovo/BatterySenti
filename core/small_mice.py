"""一批协议很短的鼠标（每个品牌一两个型号）。

资料来源：这些品牌除了 BatteryHub（krisgfx9/Wireless-Device-Battery-Monitor，GPL-3.0）以外大多找不到公开文档。
按用户同意的做法，协议事实（发什么字节、回复在第几位）取自 BatteryHub 驱动注释里记录的内容和它引用的原始来源，
代码是我们自己写的，没有翻译它的 C++。每个型号的原始来源写在下面。

- Sinowealth 接收器 258A:002F（Redragon M602-KS 等）：接口 1、FF00:0001 只有 8 字节 Feature 的集合。
  Feature 05 <命令> → 等 100 ms 读 Feature 05：命令 80 第 2 字节 = 1 表示在线；命令 90 第 2 字节 = 11、第 3 字节 = 电量。
  原始来源：OpenMouse-Project/mouse-protocol docs/redragon-m690-pro-testing.md。
- Zenith Pro 260D:1114（接收器）/1143（有线）：接口 1 FF02:0002，Compx 17 字节 08 04 … 49，回复第 6 字节电量、第 7 字节充电，
  整个回复字节和 = 0x55。原始来源：BatteryHub 作者在硬件上观察。
- Sprime PM1（1915:AC11/AC12/AC13 有线，AC1C/AD8C 接收器）：FFA0:0001，Feature 05 15 00 00 01 …（32 字节），
  读 Feature 05：[9] 电量、[10] 充电、[11] 充满、[12] 在线。原始来源：Sprime 网页驱动 sprime.pro。
- Press Play ICARUS V2 Nearlink 7768:6434：FFB2:0001，输出 06 05 …，回复 06 05 26 …，第 13 字节电量。
  原始来源：Press Play 网页驱动的 USBPcap 抓包（100% 和 90% 两次）。
- Redragon M999（Evision 接收器 320F:226F）：FF1C:0092，输出 04 <序号低> <序号高> 1A 02 …（32 字节），
  回复 04 <同序号> 1A .. 00 00 .. <电量> <状态 0/1/2>。原始来源：厂商软件的 USB 抓包（97% 对上）。
- Cooler Master MM712 / MM731（2516:01B7 接收器、0169 / 0167 有线）：接口 3 FF0A，不带编号的 46 81 00，
  回复 47 81 <型号> … [10] 电量 [11] 充电。原始来源：syntactic-spice/coolermaster-usb-protocol、riVFerd/MM731-Controller。
- Scyrox V12M（接收器 395A:0006）：接口 2 FF00:0002，输出 08 01 … [63]=09（读配置，只读），回复一串 08 01 帧，
  当前配置那一帧（[3]≠0、[4]=[5]≤3、[7] 为 1..5、[62]≠1）第 20 字节是电量。
  原始来源：late-autumn-gif/mousedock（MIT）、MoFeng2223/BrimDeck，取自 Scyrox S-Center 网页驱动。
- MCHOSE G3 V2（3837:4245 接收器、418C 有线）：FF01:0010，输出 00 | 55 30 A5 0B 2E 01 01 01 …，回复 AA 30 … [8] 电量 [9] 充电。
  原始来源：Jstdi001/MCHOSE-Monitor（MIT）。
- Niceboy MW400（248A:FA02）：接口 0 的 05 号报告（33 字节），输出 05 24 FA 48，回复 05 .. FA 48 <低> <高> <充电>，
  毫伏 = 原始值 × 990 / 240，按厂商软件的 10% 档位表换算；三个字节都是 0 表示鼠标没连上。
  原始来源：Niceboy MW400 配置程序。
- Fantech Raigor III / Raigor II WG10 等（共用的 1EA7:0066 / 0064 接收器）：FFB5:0001，8 字节报告 B5。
  输出 B5 05 00 … → 接收器分 64 帧发回状态页 B5 05 <地址> 04 d0 d1 d2 d3，地址 94 那一帧 d2 是电量；
  也可能直接推送 B5 67 <id×4> <状态> <电量>。原始来源：tuttizpro218/t20-battery docs/PROTOCOL.md。
- Chimera V2（3554:F512）：FF02:0002，Compx 17 字节；03 回复第 5 字节 ≠ 0 表示在线；04 回复第 5 字节 = 02、
  第 6 字节电量（1..100）、第 7 字节充电。原始来源：BatteryHub 作者在设备上测得。
- Machenike L7 Arctic / L7 Mix（248A:FF4C 接收器 / FF4E 有线，产品名 "L7 Mix"）：usage page 0x8C 集合，
  Feature 51 06（21 字节）→ 读 Feature 51：[4..7] = 8A 24 4E FF，[10] 低 3 位是连接方式（0 有线 / 1 接收器）、
  第 3 位是无线在线，[11] 电量，[12] 充电。原始来源：官方 L7 Mix 软件 1.0.0.8，BatteryHub docs/machenike.md。
- EWEADN（前行者）S7 / S9（372E:103D 接收器、1027 S9 Ultra 有线）：FF00:0001，Feature Report 3（64 字节）：
  03 <校验> 50 <长度> 00 <命令> <子命令> …，校验 = 后 63 字节之和；回复 03 50 <ack=0> <长度> 00 <子命令> <数据…>。
  47 00 = 在线（数据[0] = 1），4F 81 = 基本信息（数据[0] 第 7 位充电、低 7 位电量）。原始来源：EWEADN 官方网页驱动。
- Akko V9 Dash Pro（38EE:000C）、Dash V9 Ultra（38EE:000F）：FF1C:0092，64 字节报告 4：
  [0]=04 [1..2]=校验（第 3 字节起所有字节之和，小端）[3]=1A [4..]=03 00 00 55 → 回复 04 .. .. 1A … [8] 电量 [9] 充电。
  原始来源：B1Chat/BatteryWatch（MIT），Evision / CHERRY / ATK 的同一个 FF1C 通道。
- DARKRIM SHADOW（3654:6901）：接口 3 FF02:0002，65 字节。请求 00 | FE <序号> 10 00 01 00 01 02 00 01 00 <CRC16 大端>
  （CRC-16/CCITT-FALSE），回复 FE <同序号> 10 00 02 00 .. <长度 2 字节> <TLV…> <CRC>，TLV 01 的值：第 7 位充电、低 7 位电量。
  原始来源：DARKRIM 官方 HUB 程序（BatteryHub docs/darkrim.md 记录）。
- Ninjutso Sora V2（1915:AE1C 接收器、AE11 有线）：和 Sprime PM1 同一条 Feature 05 15 查询，但电量 0 表示 100%。
  原始来源：NinjaForce 程序里的 createSoraV2 readState()。
- Ninjutso Ten / Ten Air（093A:EB01 接收器、E020 有线）：FF01:0001，16 字节 Feature Report 06：06 <命令> 00 00 01 …，
  读回 06 <命令> … 第 8 字节是值；13 = 在线、12 = 电量、11 = 充电。原始来源：DrStopor/ninjutso-battery-tray、NinjaForce。
"""

import time

from .hidutil import Device, enumerate_vid

MODELS_BY_VID = {
    "258A": {"002F": ("Sinowealth 无线鼠标", "sinowealth")},
    "260D": {"1114": ("Zenith Pro", "zenith"), "1143": ("Zenith Pro（有线）", "zenith")},
    "1915": {"AC11": ("Sprime PM1（有线）", "sprime"), "AC12": ("Sprime PM1（有线）", "sprime"),
             "AC13": ("Sprime PM1（有线）", "sprime"), "AC1C": ("Sprime PM1", "sprime"), "AD8C": ("Sprime PM1", "sprime")},
    "7768": {"6434": ("Press Play ICARUS V2 Nearlink", "icarus")},
    "320F": {"226F": ("Redragon 无线鼠标", "evision")},
    "2516": {"01B7": ("Cooler Master 无线鼠标", "coolermaster"), "0169": ("Cooler Master MM712", "coolermaster"),
             "0167": ("Cooler Master MM731", "coolermaster")},
    "395A": {"0006": ("Scyrox V12M", "scyrox")},
    "3837": {"4245": ("MCHOSE G3 V2", "mchose_g3"), "418C": ("MCHOSE G3 V2（有线）", "mchose_g3")},
    "248A": {"FA02": ("Niceboy MW400", "niceboy"), "FF4C": ("Machenike L7", "machenike"),
             "FF4E": ("Machenike L7（有线）", "machenike")},
    "1EA7": {"0066": ("2.4G 无线鼠标（Raigor 等）", "raigor"), "0064": ("2.4G 无线鼠标（Raigor 等）", "raigor")},
    "3554": {"F512": ("Chimera V2", "chimera")},
    "372E": {"103D": ("EWEADN 无线鼠标", "eweadn"), "1027": ("EWEADN S9 Ultra（有线）", "eweadn")},
    "38EE": {"000C": ("Akko V9 Dash Pro", "akko"), "000F": ("Akko Dash V9 Ultra", "akko")},
    "3654": {"6901": ("DARKRIM SHADOW", "darkrim")},
    "093A": {"EB01": ("Ninjutso Ten / Ten Air", "ninjutso_ten"), "E020": ("Ninjutso Ten / Ten Air（有线）", "ninjutso_ten")},
}
MODELS_BY_VID["1915"].update({"AE1C": ("Ninjutso Sora V2", "sora"), "AE11": ("Ninjutso Sora V2（有线）", "sora")})
VID = None
MODELS = {}

COLLECTIONS = {   # 每种协议用哪个集合：(usage page, usage 或 None, 接口号 或 None)
    "sinowealth": (0xFF00, 0x0001, 1), "zenith": (0xFF02, 0x0002, 1), "sprime": (0xFFA0, 0x0001, None),
    "icarus": (0xFFB2, 0x0001, None), "evision": (0xFF1C, 0x0092, None), "coolermaster": (0xFF0A, None, 3),
    "scyrox": (0xFF00, 0x0002, 2), "mchose_g3": (0xFF01, 0x0010, None), "niceboy": (0x0001, 0x0000, 0),
    "raigor": (0xFFB5, 0x0001, None), "chimera": (0xFF02, 0x0002, None), "machenike": (0x008C, 0x0001, None),
    "eweadn": (0xFF00, 0x0001, None), "akko": (0xFF1C, 0x0092, None), "darkrim": (0xFF02, 0x0002, 3),
    "sora": (0xFFA0, 0x0001, None), "ninjutso_ten": (0xFF01, 0x0001, None),
}
NICEBOY_TABLE = [(4200, 100), (4100, 90), (4000, 80), (3900, 70), (3800, 60), (3700, 50), (3500, 40), (3400, 30), (3200, 20)]


def vidpids():
    return {(v, p) for v, models in MODELS_BY_VID.items() for p in models}


def compx_sum(f):
    return (0x55 - sum(f[:16])) & 0xFF


def read_until(h, ok, seconds=1.0, n=64):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = list(h.read(n, 100) or [])
        if r and ok(r):
            return r
    return None


def niceboy_percent(mv):
    for v, p in NICEBOY_TABLE:
        if mv >= v:
            return p
    return 10


_evision_seq = [0]


class SmallMouse(Device):
    def __init__(self, vid, pid, name, infos, style):
        super().__init__(vid, pid, name, infos)
        self.style = style
        self.wired = "有线" in name

    def candidate_paths(self):
        page, usage, iface = COLLECTIONS[self.style]
        return [i["path"] for i in self.infos if i.get("usage_page") == page
                and (usage is None or i.get("usage") == usage)
                and (iface is None or i.get("interface_number") == iface)]

    def query(self, h):
        return getattr(self, "q_" + self.style)(h)

    def q_sinowealth(self, h):
        def ask(cmd):
            if h.send_feature_report(bytes([5, cmd, 0, 0, 0, 0, 0, 0])) < 0:
                return None
            time.sleep(0.1)
            r = list(h.get_feature_report(5, 8) or [])
            return r if len(r) == 8 and r[0] == 5 and r[1] == cmd else None
        link = ask(0x80)
        if not link or link[2] != 1:
            return None, None
        r = ask(0x90)
        return (r[3], None) if r and r[2] == 0x11 and r[3] <= 100 else None

    def q_zenith(self, h):
        h.write(bytes([0x08, 0x04] + [0] * 14 + [0x49]))
        r = read_until(h, lambda r: len(r) == 17 and r[0] == 0x08 and r[1] == 0x04 and sum(r) & 0xFF == 0x55, n=17)
        if not r or r[6] > 100:
            return None
        return r[6], r[7] != 0

    def q_sprime(self, h):
        req = bytearray(32)
        req[0], req[1], req[4] = 0x05, 0x15, 0x01
        for attempt in range(4):
            if attempt:
                time.sleep(0.09)
            if h.send_feature_report(bytes(req)) < 0:
                return None
            time.sleep(0.015)
            r = list(h.get_feature_report(5, 32) or [])
            if len(r) < 13 or r[0] != 5 or r[1] != 0x15 or r[9] > 100:
                continue
            if not self.wired and r[12] == 0:
                continue                       # 接收器在，鼠标关机或不在范围
            full = r[11] != 0
            return (100 if full else r[9]), (r[10] != 0 and not full)
        return None

    def q_icarus(self, h):
        h.write(bytes([0x06, 0x05]) + bytes(62))
        r = read_until(h, lambda r: len(r) > 13 and r[0] == 0x06 and r[1] == 0x05 and r[2] == 0x26, 0.5)
        return (r[13], None) if r and r[13] <= 100 else None

    def q_evision(self, h):
        _evision_seq[0] = _evision_seq[0] % 0xFFFF + 1
        lo, hi = _evision_seq[0] & 0xFF, _evision_seq[0] >> 8
        h.write(bytes([0x04, lo, hi, 0x1A, 0x02]) + bytes(27))
        r = read_until(h, lambda r: len(r) >= 10 and r[0] == 4 and r[1] == lo and r[2] == hi and r[3] == 0x1A
                       and r[5] == 0 and r[6] == 0, n=32)
        if not r or r[8] > 100 or r[9] > 2:
            return None
        return r[8], r[9] in (1, 2)

    def q_coolermaster(self, h):
        h.write(bytes([0x00, 0x46, 0x81, 0x00]))
        r = read_until(h, lambda r: len(r) >= 13 and r[0] == 0x47 and r[1] == 0x81, 0.5)
        if not r or not 1 <= r[10] <= 100:
            return None
        if self.pid == "01B7":
            self.name = {0x50: "Cooler Master MM712", 0x70: "Cooler Master MM731"}.get(r[2], self.name)
        return r[10], r[11] != 0

    def q_scyrox(self, h):
        req = bytearray(64)
        req[0], req[1], req[63] = 0x08, 0x01, 0x09
        h.write(bytes(req))
        end, level = time.monotonic() + 1.5, None
        while time.monotonic() < end:
            r = list(h.read(64, 100) or [])
            if len(r) != 64 or r[0] != 0x08 or r[1] != 0x01:
                continue
            if r[3] == 0:
                break                          # 一串配置帧结束
            if r[62] == 1 or r[4] > 3 or r[4] != r[5] or not 1 <= r[7] <= 5:
                continue
            if r[20] <= 100:
                level = r[20]
        while h.read(64, 5):
            pass                               # 把剩下的帧读掉
        return (level, None) if level is not None else None

    def q_mchose_g3(self, h):
        h.write(bytes([0x00, 0x55, 0x30, 0xA5, 0x0B, 0x2E, 0x01, 0x01, 0x01]) + bytes(56))
        r = read_until(h, lambda r: len(r) >= 10 and r[0] == 0xAA and r[1] == 0x30, n=65)
        if not r or not 1 <= r[8] <= 100:
            return None
        return r[8], r[9] == 1

    def q_niceboy(self, h):
        h.write(bytes([0x05, 0x24, 0xFA, 0x48]) + bytes(29))
        r = read_until(h, lambda r: len(r) >= 7 and r[0] == 5 and r[2] == 0xFA and r[3] == 0x48, 0.5, n=33)
        if not r:
            return None
        if (r[4] | r[5] | r[6]) == 0:
            return None, None                  # 鼠标没连上
        mv = (r[4] | (r[5] << 8)) * 990 // 240
        return niceboy_percent(mv), r[6] != 0


def _raigor(self, h):
    h.write(bytes([0xB5, 0x05, 0, 0, 0, 0, 0, 0]))
    end = time.monotonic() + 1.2
    while time.monotonic() < end:
        r = list(h.read(8, 200) or [])
        if len(r) != 8 or r[0] != 0xB5:
            continue
        if r[1] == 0x05 and r[2] == 0x94 and r[3] == 0x04 and r[6] <= 100:
            return r[6], None
        if r[1] == 0x67 and r[7] <= 100:
            return r[7], None
    return None


def _chimera(self, h):
    def ask(cmd):
        f = [0x08, cmd] + [0] * 14
        h.write(bytes(f + [compx_sum(f)]))
        return read_until(h, lambda r: len(r) >= 17 and r[0] == 8 and r[1] == cmd and r[16] == compx_sum(r), 0.8, 17)
    link = ask(0x03)
    if not link or link[5] == 0:
        return None, None
    r = ask(0x04)
    if not r or r[5] != 0x02 or not 1 <= r[6] <= 100:
        return None
    return r[6], r[7] != 0


def _machenike(self, h):
    cable = self.pid == "FF4E"
    if h.send_feature_report(bytes([0x51, 0x06]) + bytes(19)) < 0:
        return None
    end = time.monotonic() + 0.2
    while time.monotonic() < end:
        time.sleep(0.01)
        r = list(h.get_feature_report(0x51, 21) or [])
        if len(r) != 21 or r[:2] != [0x51, 0x06] or r[4:8] != [0x8A, 0x24, 0x4E, 0xFF] or (r[10] & 7) != (0 if cable else 1):
            continue
        if not cable and not r[10] & 8:
            return None, None
        if r[11] > 100 or r[12] > 1:
            return None
        return r[11], r[12] == 1
    return None


def _eweadn(self, h):
    def ask(cmd, sub):
        req = bytearray(64)
        req[0], req[2], req[5], req[6] = 0x03, 0x50, cmd, sub
        req[1] = sum(req[1:]) & 0xFF
        if h.send_feature_report(bytes(req)) < 0:
            return None
        for _ in range(3):
            time.sleep(0.1)
            r = list(h.get_feature_report(3, 64) or [])
            if len(r) < 8 or r[0] != 3 or r[2] != 0 or r[4] != 0 or not r[3] or 6 + r[3] > len(r):
                continue
            return r[6:6 + r[3]]
        return None
    if not self.wired:
        online = ask(0x47, 0x00)
        if online is None:
            return None
        if online[0] != 1:
            return None, None
    data = ask(0x4F, 0x81)
    if not data or (data[0] & 0x7F) > 100:
        return None
    return data[0] & 0x7F, bool(data[0] & 0x80)


def ff1c_status_query():
    f = bytearray(64)
    f[0], f[3], f[4], f[7] = 0x04, 0x1A, 0x03, 0x55
    total = sum(f[3:])
    f[1], f[2] = total & 0xFF, (total >> 8) & 0xFF
    return bytes(f)


def _akko(self, h):
    for _ in range(2):
        h.write(ff1c_status_query())
        r = read_until(h, lambda r: len(r) >= 10 and r[0] == 4 and r[3] == 0x1A and r[8] <= 100, 0.4)
        if r:
            return r[8], r[9] != 0
    return None


def crc16_ccitt(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


_darkrim_seq = [0]


def darkrim_request(seq):
    body = [0xFE, seq, 0x10, 0, 1, 0, 1, 2, 0, 1, 0]
    crc = crc16_ccitt(body)
    return bytes([0] + body + [crc >> 8, crc & 0xFF])


def darkrim_parse(r, seq):
    r = list(r or [])
    if len(r) < 11 or r[0] != 0xFE or r[1] != seq or r[2:6] != [0x10, 0, 2, 0] or r[6] > 1:
        return None
    n = r[7] | (r[8] << 8)
    end = 9 + n
    if n > 53 or end + 2 > len(r) or crc16_ccitt(r[:end]) != (r[end] << 8 | r[end + 1]):
        return None
    i, value = 9, None
    while i < end:
        if end - i < 2:
            return None
        kind, size = r[i], r[i + 1]
        i += 2
        if size > end - i:
            return None
        if kind == 1:
            if size != 1 or (r[i] & 0x7F) > 100:
                return None
            value = r[i]
        i += size
    return None if value is None else (value & 0x7F, bool(value & 0x80))


def _darkrim(self, h):
    _darkrim_seq[0] = _darkrim_seq[0] % 15 + 1
    seq = _darkrim_seq[0]
    h.write(darkrim_request(seq))
    end = time.monotonic() + 0.8
    while time.monotonic() < end:
        got = darkrim_parse(h.read(65, 100), seq)
        if got:
            return got
    return None


def _sora(self, h):
    got = _sprime_like(self, h, zero_is_full=True)
    return got


def _sprime_like(self, h, zero_is_full=False):
    req = bytearray(32)
    req[0], req[1], req[4] = 0x05, 0x15, 0x01
    for attempt in range(4):
        if attempt:
            time.sleep(0.09)
        if h.send_feature_report(bytes(req)) < 0:
            return None
        time.sleep(0.015)
        r = list(h.get_feature_report(5, 32) or [])
        if len(r) < 13 or r[0] != 5 or r[1] != 0x15 or r[9] > 100:
            continue
        if not self.wired and r[12] == 0:
            continue
        if zero_is_full:
            return (100 if r[9] == 0 else r[9]), r[10] != 0
        full = r[11] != 0
        return (100 if full else r[9]), (r[10] != 0 and not full)
    return None


def _ninjutso_ten(self, h):
    def ask(cmd):
        if h.send_feature_report(bytes([0x06, cmd, 0, 0, 1]) + bytes(11)) < 0:
            return None
        for _ in range(3):
            time.sleep(0.03)
            r = list(h.get_feature_report(6, 16) or [])
            if len(r) == 16 and r[0] == 6 and r[1] == cmd:
                return r[8]
        return None
    online = ask(0x13)
    if online is None:
        return None
    if online != 1:
        return None, None
    level = ask(0x12)
    if level is None or level > 100:
        return None
    charging = ask(0x11)
    return level, None if charging is None else charging != 0


SmallMouse.q_sora = _sora
SmallMouse.q_ninjutso_ten = _ninjutso_ten
SmallMouse.q_akko = _akko
SmallMouse.q_darkrim = _darkrim
SmallMouse.q_raigor = _raigor
SmallMouse.q_chimera = _chimera
SmallMouse.q_machenike = _machenike
SmallMouse.q_eweadn = _eweadn


def _machenike_name_ok(infos):
    return any((i.get("product_string") or "") == "L7 Mix" for i in infos)


def discover(skip_vidpid):
    found = []
    for vid, models in MODELS_BY_VID.items():
        for pid, infos in enumerate_vid(vid).items():
            if pid in models and (vid, pid) not in skip_vidpid:
                name, style = models[pid]
                if style == "machenike" and not _machenike_name_ok(infos):
                    continue           # 248A 是 Telink 的 VID，很多品牌共用，只认产品名 L7 Mix
                dev = SmallMouse(vid, pid, name, infos, style)
                if dev.candidate_paths():
                    found.append(dev)
    return found

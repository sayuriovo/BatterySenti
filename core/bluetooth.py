"""读取 Windows 已经知道的蓝牙设备电量。不和设备通信，只读 Windows 的设备属性。

方法来源（只参考做法，代码自己写）：
- 电量属性键 {104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2：Microsoft Q&A 社区里的 PowerShell 示例、
  GitHub HyperNylium/Get-Bluetooth-Battery-Persentage、nikvoronin/WmiPnp 都用这个键。
- 连接状态键 {83DA6326-97A6-4088-9453-A1923F573B29} 15（False = 已断开）：nikvoronin/WmiPnp 的说明。
- 耳机的电量不在设备本身的节点上，在它的 "Hands-Free AG" 服务节点上；连接状态在设备本身的节点上
  （nikvoronin/WmiPnp）。同一台设备的节点用实例 ID 里的蓝牙地址对上（做法参考 HeyOkay/HaloBattery，MIT）。

v1.06：以前只查"蓝牙"这一类设备，Hands-Free 节点不在这一类里，所以经典蓝牙耳机在 Windows 设置里有电量、这里却没有
（B 站用户 EDIFIER W820NB）。现在按实例 ID 查所有蓝牙节点，再按地址合并。
读取改用 Windows 的 cfgmgr32（Microsoft 文档 CM_Get_DevNode_PropertyW），很快，可以几秒看一次有没有新连上的设备；
用不了时退回 PowerShell。两种都不需要管理员权限。
"""

import ctypes
import json
import re
import subprocess
import sys
import uuid

from .i18n import tr

BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"
CONNECTED_KEY = "{83DA6326-97A6-4088-9453-A1923F573B29} 15"
NAME_KEY = "{B725F130-47EF-101A-A5F1-02608C9EEBAC} 10"

SCRIPT = f"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$out = foreach ($d in Get-CimInstance Win32_PnPEntity -Filter "PNPDeviceID LIKE 'BTH%'") {{
  $b = (Get-PnpDeviceProperty -InstanceId $d.PNPDeviceID -KeyName '{BATTERY_KEY}').Data
  $root = $d.PNPDeviceID -match '^BTH(ENUM|LE)\\\\DEV_'
  if ($root -or $b -ne $null) {{
    $c = (Get-PnpDeviceProperty -InstanceId $d.PNPDeviceID -KeyName '{CONNECTED_KEY}').Data
    [pscustomobject]@{{ id = $d.PNPDeviceID; name = $d.Name; battery = $b; connected = $c }}
  }}
}}
ConvertTo-Json -Compress -InputObject @($out)
"""

KIND_WORDS = [
    ("headset", r"buds|headphone|headset|earphone|airpods|wh-|wf-|耳机|耳麦|soundcore|jbl|bose"),
    ("mouse", r"mouse|鼠标|mx master|basilisk|viper|deathadder"),
    ("keyboard", r"keyboard|键盘|keys"),
    ("gamepad", r"controller|gamepad|手柄|xbox|dualsense|dualshock"),
]


def guess_kind(name):
    for kind, pattern in KIND_WORDS:
        if re.search(pattern, name or "", re.I):
            return kind
    return "bluetooth"


ROOT = re.compile(r"^BTH(?:ENUM|LE)\\DEV_[0-9A-F]{12}", re.I)
AUDIO_SERVICES = re.compile(r"\{0000(?:1108|110B|111E|1131)-", re.I)      # 耳机一侧的音频服务
HANDS_FREE = re.compile(r"\s+(?:Hands-Free(?:\s+AG)?(?:\s+Audio)?|Stereo)\s*$", re.I)


def address(instance_id):
    """实例 ID 里的蓝牙地址（12 位十六进制）。设备节点是 DEV_ 后面那段，服务节点在最后面。没有就返回 None。"""
    m = re.search(r"DEV_([0-9A-F]{12})(?![0-9A-F])", instance_id, re.I)
    if m:
        return m.group(1).upper()
    found = re.findall(r"(?<![0-9A-F])[0-9A-F]{12}(?![0-9A-F])", instance_id, re.I)
    return found[-1].upper() if found else None


def _percent(value):
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return None
    return pct if 0 <= pct <= 100 else None


def merge(nodes):
    """[{id, name, battery, connected}]（一台设备可能有好几个节点）→ 一台设备一项。"""
    groups = {}
    for n in nodes:
        node_id = str(n.get("id") or n.get("name") or "")
        groups.setdefault(address(node_id) or node_id, []).append(dict(n, id=node_id))
    devices = []
    for group in groups.values():
        with_level = [n for n in group if _percent(n.get("battery")) is not None]
        if not with_level:
            continue
        # 设备本身的节点有电量就用它（和以前的版本是同一个 id，用户改的名字、隐藏设置不会丢）
        source = min(with_level, key=lambda n: (not ROOT.match(n["id"]), n["id"]))
        roots = [n for n in group if ROOT.match(n["id"])]
        states = [n.get("connected") for n in (roots or group) if n.get("connected") is not None]
        name = next((n["name"] for n in roots if n.get("name")), None) or HANDS_FREE.sub("", source.get("name") or "")
        name = name.strip() or tr("蓝牙设备", "Bluetooth device")
        kind = guess_kind(name)
        if kind == "bluetooth" and any(AUDIO_SERVICES.search(n["id"]) for n in group):
            kind = "headset"
        devices.append({"id": "bt:" + source["id"], "name": name, "kind": kind,
                        "pct": _percent(source["battery"]),
                        # 读不到连接状态的设备当作已连接（有些设备没有这个属性）
                        "connected": any(states) if states else True})
    return devices


def parse(text):
    """把 PowerShell 输出的 JSON 变成设备列表。单独拿出来方便测试。"""
    text = (text or "").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    return merge([d for d in data or [] if isinstance(d, dict)])


# ---------- cfgmgr32 ----------
class _PropKey(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", ctypes.c_uint32)]


def _prop_key(text):
    guid, pid = text.split()
    return _PropKey((ctypes.c_ubyte * 16)(*uuid.UUID(guid).bytes_le), int(pid))


ENUMERATORS = ("BTHENUM", "BTHLE", "BTHLEDEVICE", "BTHHFENUM")
TYPE_BYTE, TYPE_BOOL, TYPE_STRING = 0x03, 0x11, 0x12      # DEVPROP_TYPE_*
CR_SUCCESS = 0


def decode_property(kind, data):
    if kind == TYPE_BYTE and len(data) == 1:
        return data[0]
    if kind == TYPE_BOOL and len(data) == 1:
        return data[0] != 0
    if kind == TYPE_STRING:
        return data.decode("utf-16-le", errors="replace").rstrip("\0")
    return None


def _cfgmgr():
    dll = ctypes.WinDLL("cfgmgr32")
    ulong, ptr = ctypes.c_uint32, ctypes.POINTER
    dll.CM_Get_Device_ID_List_SizeW.argtypes = [ptr(ulong), ctypes.c_wchar_p, ulong]
    dll.CM_Get_Device_ID_ListW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ulong, ulong]
    dll.CM_Locate_DevNodeW.argtypes = [ptr(ulong), ctypes.c_wchar_p, ulong]
    dll.CM_Get_DevNode_PropertyW.argtypes = [ulong, ptr(_PropKey), ptr(ulong), ctypes.c_void_p, ptr(ulong), ulong]
    return dll


def _native_nodes():
    """所有插着 / 配对着的蓝牙节点。cfgmgr32 用不了时抛异常。"""
    dll = _cfgmgr()
    keys = {"battery": _prop_key(BATTERY_KEY), "connected": _prop_key(CONNECTED_KEY), "name": _prop_key(NAME_KEY)}
    nodes, listed = [], False
    for enumerator in ENUMERATORS:
        size = ctypes.c_uint32()
        if dll.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, 1) != CR_SUCCESS:   # 1 = 按枚举器过滤
            continue        # 这台电脑上没有这种节点
        size.value += 1024  # 两次调用之间可能多出设备
        buf = ctypes.create_unicode_buffer(size.value)
        if dll.CM_Get_Device_ID_ListW(enumerator, buf, size.value, 1) != CR_SUCCESS:
            continue
        listed = True
        for node_id in filter(None, buf[:].split("\0")):
            inst = ctypes.c_uint32()
            if dll.CM_Locate_DevNodeW(ctypes.byref(inst), node_id, 0) != CR_SUCCESS:
                continue    # 现在不在（比如取消配对了的旧记录）
            node = {"id": node_id}
            for field, key in keys.items():
                kind, length, data = ctypes.c_uint32(), ctypes.c_uint32(1024), ctypes.create_string_buffer(1024)
                ok = dll.CM_Get_DevNode_PropertyW(inst, ctypes.byref(key), ctypes.byref(kind), data,
                                                  ctypes.byref(length), 0) == CR_SUCCESS
                node[field] = decode_property(kind.value, data.raw[:length.value]) if ok else None
            nodes.append(node)
    if not listed:
        raise OSError("cfgmgr32: no Bluetooth nodes listed")
    return nodes


def quick_scan():
    """只用 cfgmgr32 读（几毫秒到几十毫秒）。用不了时返回 None。"""
    if sys.platform != "win32":
        return None
    try:
        return merge(_native_nodes())
    except (OSError, AttributeError, ValueError):
        return None


def scan(timeout=60):
    """返回 [{id, name, kind, pct, connected}]。PowerShell 很慢（实测 20–25 秒），超时会抛异常，调用的地方保留上次读数。"""
    if sys.platform != "win32":
        return []
    found = quick_scan()
    if found is not None:
        return found
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=0x08000000)  # CREATE_NO_WINDOW：不弹黑窗口
    return parse(result.stdout)

"""Xbox 手柄（以及接在手柄上的耳机）电量，用 Windows 自带的 XInput 接口读取。不直接和设备通信。

来源：Microsoft 文档 XInputGetBatteryInformation（xinput1_4.dll）
- 电池类型：0 未连接，1 有线（没有电池），2 碱性电池，3 镍氢电池，0xFF 未知
- 电量只有四档：0 空，1 低，2 中，3 满（Windows 不提供百分比）

v0.35：用户实测，有线手柄拔掉后出现"Xbox 手柄 1"和"Xbox 耳机 1–4"，全是 60%（"中"档）。
空的槽位也返回了成功，电池类型不是 0/1（多半是 0xFF 未知），以前只排除 0 和 1，就当成了有电池。
现在：先用 XInputGetState 确认这个槽位真的接着手柄；电池类型必须是 2 或 3 才显示；
耳机只在所在手柄已连接时才查。每次读到的原始值写进日志，方便排查。

v0.36：用户实测 v0.35，有线手柄插着、手柄上没插耳机，仍然显示"Xbox 手柄 1 60%""Xbox 耳机 1 60%"。
（v0.35 的日志写到了别的 logger，日志文件里看不到原始值，已改。）
没插耳机也报有电池，说明插线时 XInput 给的电池信息不可信。现在：
- 手柄：XInputGetCapabilities 的 Flags 里要有 XINPUT_CAPS_WIRELESS（0x0002，Microsoft 文档"设备是无线的"）才显示；
- 耳机：XInputGetAudioDeviceIds（xinput1_4）要真的返回耳机的音频设备 ID 才显示；没有这个函数（xinput9_1_0）就不显示耳机。
"""

import ctypes
import logging
import sys
from .i18n import tr

log = logging.getLogger("battery")

LEVEL_TO_PERCENT = {0: 5, 1: 25, 2: 60, 3: 100}  # 四档换成大概的百分比，只用来显示和比较
DEV_GAMEPAD, DEV_HEADSET = 0, 1


BATTERY_TYPES = (2, 3)    # 碱性、镍氢；0 未连接、1 有线、0xFF 未知都不显示


class BatteryInfo(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


XINPUT_CAPS_WIRELESS = 0x0002


class Gamepad(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_uint16), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_int16), ("sThumbLY", ctypes.c_int16),
                ("sThumbRX", ctypes.c_int16), ("sThumbRY", ctypes.c_int16)]


class Capabilities(ctypes.Structure):
    """XINPUT_CAPABILITIES：只用 Flags 判断是不是无线。"""
    _fields_ = [("Type", ctypes.c_ubyte), ("SubType", ctypes.c_ubyte), ("Flags", ctypes.c_uint16),
                ("Gamepad", Gamepad), ("wLeftMotorSpeed", ctypes.c_uint16), ("wRightMotorSpeed", ctypes.c_uint16)]


class State(ctypes.Structure):
    """XINPUT_STATE：只用来判断槽位有没有接着手柄，内容不看。"""
    _fields_ = [("dwPacketNumber", ctypes.c_uint32), ("wButtons", ctypes.c_uint16),
                ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_int16), ("sThumbLY", ctypes.c_int16),
                ("sThumbRX", ctypes.c_int16), ("sThumbRY", ctypes.c_int16)]


_dll = None
_last_raw = {}


def _xinput():
    global _dll
    if _dll is None and sys.platform == "win32":
        for name in ("xinput1_4", "xinput9_1_0"):
            try:
                _dll = ctypes.WinDLL(name)
                _dll.XInputGetBatteryInformation.argtypes = [ctypes.c_uint, ctypes.c_ubyte,
                                                             ctypes.POINTER(BatteryInfo)]
                _dll.XInputGetBatteryInformation.restype = ctypes.c_uint
                _dll.XInputGetState.argtypes = [ctypes.c_uint, ctypes.POINTER(State)]
                _dll.XInputGetState.restype = ctypes.c_uint
                _dll.XInputGetCapabilities.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(Capabilities)]
                _dll.XInputGetCapabilities.restype = ctypes.c_uint
                break
            except (OSError, AttributeError):
                _dll = None
    return _dll


def _has_headset(dll, user):
    """手柄上接没接耳机：XInputGetAudioDeviceIds 返回空的设备 ID 就是没接。没有这个函数时当作没接。"""
    fn = getattr(dll, "XInputGetAudioDeviceIds", None)
    if fn is None:
        return False
    render, capture = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    n_render, n_capture = ctypes.c_uint(256), ctypes.c_uint(256)
    try:
        if fn(user, render, ctypes.byref(n_render), capture, ctypes.byref(n_capture)) != 0:
            return False
    except Exception:
        return False
    return bool(n_render.value and render.value) or bool(n_capture.value and capture.value)


def scan():
    """返回 [{id, name, kind, pct, approx}]，只包含有电池、已连接的设备。"""
    dll = _xinput()
    if dll is None:
        return []
    found = []
    for user in range(4):
        if dll.XInputGetState(user, ctypes.byref(State())) != 0:
            continue    # 这个槽位没有手柄（耳机是接在手柄上的，也一起跳过）
        caps = Capabilities()
        flags = caps.Flags if dll.XInputGetCapabilities(user, 0, ctypes.byref(caps)) == 0 else None
        wireless = flags is not None and bool(flags & XINPUT_CAPS_WIRELESS)
        headset = _has_headset(dll, user)
        for devtype, label, kind in ((DEV_GAMEPAD, tr("Xbox 手柄", "Xbox controller"), "gamepad"),
                                     (DEV_HEADSET, tr("Xbox 耳机", "Xbox headset"), "headset")):
            info = BatteryInfo()
            if dll.XInputGetBatteryInformation(user, devtype, ctypes.byref(info)) != 0:
                continue
            raw = (info.BatteryType, info.BatteryLevel, flags, wireless, headset)
            if _last_raw.get((user, devtype)) != raw:    # 变了才写日志，不刷屏
                _last_raw[(user, devtype)] = raw
                log.info("XInput 槽位 %d %s：电池类型 %d，电量档 %d，Flags %s（无线 %s），手柄上有耳机 %s",
                         user + 1, label, *raw)
            if info.BatteryType not in BATTERY_TYPES:
                continue
            if devtype == DEV_GAMEPAD and not wireless:
                continue    # 插着线：电池信息不可信（实测会报假的"中"档）
            if devtype == DEV_HEADSET and not headset:
                continue    # 手柄上没有耳机
            found.append({"id": f"xinput:{user}:{devtype}", "name": f"{label} {user + 1}", "kind": kind,
                          "pct": LEVEL_TO_PERCENT.get(info.BatteryLevel)})
    return found

"""读取 Windows 已经知道的蓝牙设备电量。不和设备通信，只读 Windows 的设备属性。

方法来源（只参考做法，代码自己写）：
- 电量属性键 {104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2：Microsoft Q&A 社区里的 PowerShell 示例、
  GitHub HyperNylium/Get-Bluetooth-Battery-Persentage、nikvoronin/WmiPnp 都用这个键。
- 连接状态键 {83DA6326-97A6-4088-9453-A1923F573B29} 15（False = 已断开）：nikvoronin/WmiPnp 的说明。
- 用 PowerShell 自带的 Get-PnpDevice / Get-PnpDeviceProperty 读取，不需要管理员权限。
"""

import json
import re
import subprocess
import sys
from .i18n import tr

BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"
CONNECTED_KEY = "{83DA6326-97A6-4088-9453-A1923F573B29} 15"

SCRIPT = f"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$out = foreach ($d in Get-PnpDevice -Class Bluetooth -PresentOnly) {{
  $b = (Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName '{BATTERY_KEY}').Data
  if ($b -ne $null) {{
    $c = (Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName '{CONNECTED_KEY}').Data
    [pscustomobject]@{{ id = $d.InstanceId; name = $d.FriendlyName; battery = [int]$b; connected = $c }}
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


def parse(text):
    """把 PowerShell 输出的 JSON 变成设备列表。单独拿出来方便测试。"""
    text = (text or "").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    devices = []
    for d in data or []:
        try:
            pct = int(d.get("battery"))
        except (TypeError, ValueError):
            continue
        if not 0 <= pct <= 100:
            continue
        name = (d.get("name") or tr("蓝牙设备", "Bluetooth device")).strip()
        devices.append({
            "id": "bt:" + str(d.get("id", name)),
            "name": name,
            "kind": guess_kind(name),
            "pct": pct,
            # 读不到连接状态的设备当作已连接（有些设备没有这个属性）
            "connected": d.get("connected") is not False,
        })
    return devices


def scan(timeout=25):
    """返回 [{id, name, kind, pct, connected}]。失败时返回空列表。"""
    if sys.platform != "win32":
        return []
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=0x08000000)  # CREATE_NO_WINDOW：不弹黑窗口
    return parse(result.stdout)

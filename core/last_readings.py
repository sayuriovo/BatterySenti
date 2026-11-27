"""程序重启后接着显示刚才的电量。

每次读到电量就记下（设备、电量、时间），存在 %LOCALAPPDATA%\\BatteryTray\\last_readings.json。
启动时只用 30 分钟以内的：程序重启、更新、崩溃后马上能看到电量；
隔夜开机这种情况，设备可能已经充过电，旧读数会误导，就不显示，等设备自己回应（和以前一样）。
"""
import json
import time

from .paths import DATA_ROOT

FILE = DATA_ROOT / "last_readings.json"
MAX_AGE = 30 * 60


def load(now=None):
    now = time.time() if now is None else now
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for dev_id, r in (data.items() if isinstance(data, dict) else []):
        try:
            pct, at = r["pct"], float(r["at"])
        except (KeyError, TypeError, ValueError):
            continue
        if type(pct) is int and 0 <= pct <= 100 and 0 <= now - at <= MAX_AGE:
            out[dev_id] = {"pct": pct, "charging": r.get("charging") if isinstance(r.get("charging"), bool) else None,
                           "at": at}
    return out


def save(readings):
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(readings), encoding="utf-8")
        tmp.replace(FILE)
        return True
    except OSError:
        return False

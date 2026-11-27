"""手动估算电量：程序读不到电量的设备，用户自己填续航时间，程序按使用时间往下扣。

- 设置（设置窗口写）：settings.json 的 "manual"，每个设备一条：
  {"manual:VID:PID": {"name", "kind", "vid", "pid", "hours": 续航小时, "start_pct": 起始电量, "reset_at": 充满/设置的时间}}
- 用掉的时间（托盘程序写）：%LOCALAPPDATA%\\BatteryTray\\manual_usage.json  {"manual:VID:PID": {"used": 秒, "reset_at": ...}}
  设置窗口点"已充满"会更新 reset_at，托盘程序看到 reset_at 变了，就把用掉的时间清零。

怎么算"使用时间"：只算这个设备的接收器插在电脑上、并且托盘程序在运行的时间。
电脑关机、睡眠、接收器拔掉的时候不扣（官方续航一般指连续使用的时间）。
两次读取之间隔得太久（多半是电脑睡眠了），这段只按一个读取间隔算。
"""

import json
import time

from .paths import DATA_ROOT

USAGE_FILE = DATA_ROOT / "manual_usage.json"
KINDS = ("mouse", "keyboard", "headset", "gamepad", "device")
MAX_HOURS = 5000


def clean(value):
    """settings.json 里 "manual" 这一项：只留格式正确的条目。"""
    out = {}
    if not isinstance(value, dict):
        return out
    for key, cfg in list(value.items())[:50]:
        if not isinstance(cfg, dict):
            continue
        try:
            vid, pid = f"{int(str(cfg['vid']), 16):04X}", f"{int(str(cfg['pid']), 16):04X}"
            hours = float(cfg["hours"])
            start = int(cfg.get("start_pct", 100))
            reset_at = float(cfg.get("reset_at", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if not (0.5 <= hours <= MAX_HOURS) or not (1 <= start <= 100):
            continue
        out[f"manual:{vid}:{pid}"] = {
            "name": str(cfg.get("name") or f"{vid}:{pid}").strip()[:40],
            "kind": cfg.get("kind") if cfg.get("kind") in KINDS else "mouse",
            "vid": vid, "pid": pid, "hours": round(hours, 1), "start_pct": start, "reset_at": reset_at}
    return out


def estimate(cfg, used_seconds):
    """起始电量 − 用掉的时间 ÷ 续航。不会低于 0。"""
    used_pct = used_seconds / 3600 / cfg["hours"] * 100
    return max(0, round(cfg["start_pct"] - used_pct))


def load_usage():
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_usage(usage):
    try:
        USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = USAGE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(usage), encoding="utf-8")
        tmp.replace(USAGE_FILE)
    except OSError:
        pass


class Tracker:
    """托盘程序每轮读取时调用 tick()：给插着的手动设备记使用时间，返回每个设备的估算结果。"""

    def __init__(self, poll_seconds):
        self.usage = load_usage()
        self.poll_seconds = poll_seconds
        self.last = None

    def tick(self, configs, present, now=None):
        """configs: settings["manual"]；present: 插着的 (VID, PID) 集合。
        返回 {设备 id: (估算电量, 是否插着, 已用小时)}。"""
        now = time.time() if now is None else now
        step = 0.0
        if self.last is not None:
            # 正常是一个读取间隔；隔得太久多半是电脑睡眠或休眠了，最多算一个间隔加一分钟
            step = max(0.0, min(now - self.last, self.poll_seconds + 60))
        self.last = now
        out = {}
        for dev_id, cfg in configs.items():
            u = self.usage.get(dev_id)
            dev_step = step
            if not isinstance(u, dict) or u.get("reset_at") != cfg["reset_at"]:
                # 新设置的或刚点了"已充满"：只算点了之后的时间
                u = {"used": 0.0, "reset_at": cfg["reset_at"]}
                dev_step = max(0.0, min(step, now - cfg["reset_at"]))
            here = (cfg["vid"], cfg["pid"]) in present
            if here:
                u["used"] = float(u.get("used", 0)) + dev_step
            self.usage[dev_id] = u
            out[dev_id] = (estimate(cfg, u["used"]), here, u["used"] / 3600)
        for gone in [k for k in self.usage if k not in configs]:
            del self.usage[gone]
        save_usage(self.usage)
        return out

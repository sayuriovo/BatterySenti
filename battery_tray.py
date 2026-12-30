"""Windows 托盘电量显示 —— v22 Preview。

用法（在项目文件夹里）：
    python battery_tray.py --demo     演示模式：不碰任何硬件，用假数据测试界面
    python battery_tray.py --once     不开托盘，只在命令行读一次电量并打印
    python battery_tray.py --widget-test   只测试任务栏上的电量显示（假数据，15 秒后自动退出）
    pythonw battery_tray.py           正式运行（不弹黑色命令行窗口）
"""

import argparse
import logging
import os
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # 从别的目录启动也能找到 core/
from core.paths import FROZEN, LOG_DIR, ensure_dirs  # noqa: E402  （只用标准库，不会失败）


def tell_user(message, title="BatterySenti", error=False):
    """pythonw 没有命令行窗口，print 的内容看不见，所以这时改用弹窗。"""
    if sys.stdout is not None:
        print(message)
        return
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10 if error else 0x40)


def report_crash(exc):
    """启动失败或运行中崩溃：从源码运行缺依赖时提示怎么装；其他情况交给 core/crash_report.py
    （写 logs/crash.log + 弹 BatterySenti 的报错窗口，v1.04）。"""
    if not (isinstance(exc, ImportError) and not FROZEN):
        try:
            from core import crash_report
            crash_report.handle(type(exc), exc, exc.__traceback__)
            return
        except Exception:
            pass        # 报错窗口模块本身坏了：退回到下面的旧做法
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        ensure_dirs()
        with open(LOG_DIR / "crash.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f"  Python {sys.version}\n{text}\n")
    except OSError:
        pass
    if isinstance(exc, ImportError) and not FROZEN:
        hint = (f"缺少依赖：{exc.name or exc}\n\n"
                f"请在这个文件夹里打开命令行，运行：\n"
                f'"{sys.executable}" -m pip install -r requirements.txt\n\n'
                f"或者直接双击 start.bat。")
    else:
        hint = f"启动失败：{exc}\n\n详细信息在 {LOG_DIR / 'crash.log'}"
    tell_user(hint, "BatterySenti · 启动失败 / failed to start", error=True)


try:
    from core.config import load_devices
    from core.icon import make_icon
    from core.i18n import LEVELS, LOW_LEVELS, bi, lang, level_text, loc, name_en, set_language, tr
    from core.settings import load_settings, settings_mtime, take_command, write_pid, write_state
    from core.taskbar_widget import TaskbarWidget, enable_dpi_awareness
    from core.desktop_widget import DesktopWidget
    from core.tray_panel import TrayPanel
except Exception as _e:  # 依赖没装、文件缺失等
    report_crash(_e)
    sys.exit(1)

log = logging.getLogger("battery")


def setup_logging():
    ensure_dirs()
    handler = RotatingFileHandler(LOG_DIR / "battery.log", maxBytes=500_000,
                                  backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


class DemoReader:
    """演示用：电量每次读取掉 7%，不碰硬件。"""

    def __init__(self, start):
        self.value = start

    def read_percent(self):
        self.value = self.value - 7 if self.value > 10 else 100
        return self.value, False


class Monitor:
    """设备有三种来源：
    - protocol：devices.json 里配置过的设备（抓包或开源资料得到的读取报文）
    - bluetooth：Windows 已知电量的蓝牙设备（只读系统属性）
    - hid：描述符里声明了 HID 标准电量字段的设备（按标准读取）
    - family：常见品牌的协议族（Logitech HID++、Razer 鼠标），按开源资料里列出的型号读取
    """

    HID_RESCAN_EVERY = 6  # 每读 6 轮重新扫描一次标准 HID 设备（插拔也会触发）

    def __init__(self, demo=False):
        _, configured = load_devices()
        self.demo = demo
        self.devices = []
        self.readers = {}
        self.state = {}
        from core import last_readings
        self.restored = {} if demo else last_readings.load()   # 程序重启前不久的读数（30 分钟内）
        self.saved_readings = dict(self.restored)
        for i, dev in enumerate(configured):
            dev = dict(dev, source="protocol")
            self._add(dev)
            if demo:
                self.readers[dev["id"]] = DemoReader(start=100 - i * 30)
                self.state[dev["id"]]["note"] = None
            elif dev["ready"]:
                from core.safe_hid import SafeReader
                self.readers[dev["id"]] = SafeReader(dev)
        self.configured_vidpid = {(d["vid"], d["pid"]) for d in configured}
        self.builtin_vidpid = set(self.configured_vidpid)
        self.community_key = None
        self.hid_devices = {}
        self.logi = {}      # pid -> {"rx": Receiver, "devices": [...], "age": 轮数}
        from core.batteryhub import Runner
        self.engine = Runner()      # 官方 BatteryHub 的 --json 接口，读我们还没适配的设备
        self.engine_claimed = set()
        self.engine_active = False
        self.headset_claimed = set()
        self._protocol_last = {}
        self.razers = {}    # pid -> RazerMouse
        self.family_objs = {}  # 其他品牌模块找到的设备对象
        self.trends = {}       # 设备 → 电量走势（推断"可能在充电"用）

        self.hid_scan_count = 0
        self.hid_paths = None
        self.icon = None
        self.widget = None
        self.desktop = None
        self.panel = None           # 左键弹出的托盘面板（v1.02，core/tray_panel.py）
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.apply_settings()

    def load_community(self):
        """加载用户在设置里确认启用的社区设备库定义。设置或设备库版本变了就重新加载。"""
        from core import library
        cur = library.current() or {}
        key = (cur.get("ref"), tuple(self.settings["library_enabled"]))
        if key == self.community_key or self.demo:
            return
        self.community_key = key
        # 先移除旧的社区设备
        old = [d for d in self.devices if d.get("origin") == "community"]
        for d in old:
            self.devices.remove(d)
            self.state.pop(d["id"], None)
            self.readers.pop(d["id"], None)
        try:
            defs = library.load_enabled(self.settings["library_enabled"])
        except Exception:
            log.exception("加载社区设备库出错")
            defs = []
        from core.safe_hid import SafeReader
        for dev in defs:
            dev["source"] = "protocol"
            self._add(dev)
            self.readers[dev["id"]] = SafeReader(dev)
        self.community_vidpid = {(d["vid"], d["pid"]) for d in defs}
        self._update_configured()
        if defs or old:
            log.info("社区设备库：启用 %d 个定义", len(defs))

    def _update_configured(self):
        """我们自己按协议读的设备：devices.json + 社区设备库 + 用户抓包学到的。BatteryHub 和其他模块不碰它们。"""
        self.configured_vidpid = (self.builtin_vidpid | getattr(self, "community_vidpid", set())
                                  | getattr(self, "learned_vidpid", set()))

    def load_learned(self):
        """用户在设置窗口"从官方驱动学"保存的定义（core/capture_learn.py）。文件变了就重新加载。"""
        from core import capture_learn
        try:
            key = capture_learn.LEARNED_FILE.stat().st_mtime
        except OSError:
            key = None
        if key == getattr(self, "learned_key", "unset") or self.demo:
            return
        self.learned_key = key
        old = [d for d in self.devices if d.get("origin") == "learned"]
        for d in old:
            self.devices.remove(d)
            self.state.pop(d["id"], None)
            self.readers.pop(d["id"], None)
        try:
            defs = capture_learn.load_all()
        except Exception:
            log.exception("加载学到的设备定义出错")
            defs = []
        from core.safe_hid import SafeReader
        ready = []
        for dev in defs:
            if not dev["ready"]:
                log.warning("学到的定义 %s 没通过核对：%s", dev["name"], dev["problem"])
                continue
            dev["source"] = "protocol"
            self._add(dev)
            self.readers[dev["id"]] = SafeReader(dev)
            ready.append(dev)
        self.learned_vidpid = {(d["vid"], d["pid"]) for d in ready}
        self._update_configured()
        if defs or old:
            log.info("抓包学到的设备：%d 个", len(ready))

    def _add(self, dev):
        """登记一个设备（自动发现的设备第一次出现时调用）。"""
        if dev["id"] in self.state:
            return
        dev.setdefault("ready", True)
        dev.setdefault("problem", None)
        self.devices.append(dev)
        self.state[dev["id"]] = {"pct": None, "charging": None, "note": dev["problem"],
                                 "warned": False, "present": self.demo}
        old = self.__dict__.setdefault("restored", {}).pop(dev["id"], None)
        if old and dev["ready"]:
            # 重启前 30 分钟内的读数：先显示成旧读数，标明时间；读到新的就替换。不触发低电量提醒
            self.state[dev["id"]].update(pct=old["pct"], charging=old.get("charging"), stale=True, at=old["at"],
                                         time=time.strftime("%H:%M", time.localtime(old["at"])),
                                         note=bi("程序重启前的读数；设备还没回应", "Reading from before the restart; no reply yet"))

    def _poll_manual(self):
        """用户自己填了续航的设备：按使用时间估算电量（core/manual_battery.py）。"""
        from core import manual_battery
        configs = self.settings.get("manual") or {}
        if not configs and not any(d["source"] == "manual" for d in self.devices):
            return
        if getattr(self, "manual", None) is None:
            self.manual = manual_battery.Tracker(self.settings["poll_seconds"])
        self.manual.poll_seconds = self.settings["poll_seconds"]
        try:
            import hid
            present = {(f"{i['vendor_id']:04X}", f"{i['product_id']:04X}") for i in hid.enumerate()}
        except Exception:
            present = set()
        # 程序后来能真正读到电量的接收器（比如更新后适配了），就不再显示估算
        readable = {(d["vid"], d["pid"]) for d in self.devices
                    if d["source"] != "manual" and d.get("vid") and self.state[d["id"]]["pct"] is not None}
        results = self.manual.tick(configs, present)
        for dev in self.devices:
            if dev["source"] == "manual" and dev["id"] not in configs:
                self._absent(dev)
        for dev_id, cfg in configs.items():
            pct, here, used_h = results[dev_id]
            self._add({"id": dev_id, "name": cfg["name"], "kind": cfg["kind"], "vid": cfg["vid"], "pid": cfg["pid"],
                       "chip": False, "source": "manual"})
            dev = next(d for d in self.devices if d["id"] == dev_id)
            dev.update(name=cfg["name"], kind=cfg["kind"])
            st = self.state[dev_id]
            if not here or (cfg["vid"], cfg["pid"]) in readable:
                self._absent(dev)
                continue
            st["present"] = True
            self._record(dev, pct, False)    # 传 False：估算值只会往下走，充满后跳回来不能当成"在充电"
            st["charging"] = None
            used_up = pct == 0
            st["note"] = bi(f"估算：续航 {cfg['hours']:g} 小时，充满后已用 {used_h:.1f} 小时。可能不准"
                            + ("；估算已用完，充电后在设置里点“已充满”" if used_up else ""),
                            f"Estimate: {cfg['hours']:g} h battery life, {used_h:.1f} h used since full. May be off"
                            + ("; estimate used up, click Fully charged in settings after charging" if used_up else ""))
            st["estimated"] = True

    def apply_settings(self):
        """读取 settings.json（设置窗口保存的）。托盘程序运行中也会定时检查并自动应用。"""
        self.settings = load_settings()
        self.settings_time = settings_mtime()
        set_language(self.settings.get("language", "auto"))
        self.low = self.settings["low_battery_percent"]
        self.hidden = set(self.settings["hidden_devices"])
        if hasattr(self, "builtin_vidpid"):
            self.load_community()

    # ---------- 读取 ----------
    def shown(self, dev):
        """插在电脑上、并且用户没有在设置里隐藏的设备才显示。"""
        return self.state[dev["id"]]["present"] and dev["id"] not in self.hidden

    def _record(self, dev, pct, charging=None):
        """记录一次读取结果。读不到时保留上一次的读数并标成旧读数。"""
        st = self.state[dev["id"]]
        if pct is not None:
            guess = False
            if charging is None:
                guess = self._charge_trend(dev["id"], pct)
            else:
                self.__dict__.setdefault("trends", {}).pop(dev["id"], None)
            st.update(pct=pct, charging=True if guess else charging, charging_guess=guess, note=None, stale=False,
                      time=time.strftime("%H:%M"), at=time.time())
        elif st.get("time"):
            st["stale"] = True
            st["note"] = bi("休眠或未连接", "Asleep or not connected")
        else:
            st["note"] = bi("休眠或未连接（动一下设备再点立即刷新）", "Asleep or not connected (move it, then Refresh now)")
        log.info("%s: %s", dev["name"], st["pct"] if st["pct"] is not None else loc(st["note"]))
        self.check_low(dev, st)

    def _charge_trend(self, dev_id, pct):
        """设备不报充电状态时，按电量走势推断"可能在充电"（思路同 BatteryHub 对卓威按电压走势推断）：
        比最低点高 3 个百分点以上算在充，比充电时的最高点低 2 个百分点以上算停。只是推断，界面上标"可能"。"""
        trends = self.__dict__.setdefault("trends", {})
        t = trends.get(dev_id)
        now = time.monotonic()
        if t is None:
            trends[dev_id] = {"charging": False, "peak": pct, "trough": pct, "rose": now}
            return False
        if t["charging"]:
            if pct > t["peak"]:
                t.update(peak=pct, rose=now)
            if pct <= t["peak"] - 2 or now - t.get("rose", now) > GUESS_TIMEOUT:
                # 掉了 2 个点，或者 10 分钟没再涨（比如满电后拔了线，电量一直是 100）：不再当成在充电
                t.update(charging=False, trough=pct)
        else:
            t["trough"] = min(t["trough"], pct)
            if pct >= t["trough"] + 3:
                t.update(charging=True, peak=pct, rose=now)
        return t["charging"]

    def charging_devices(self):
        """现在正在充电（确认的或者按电量上升推断的）、而且插着的设备。"""
        return [d for d in self.devices
                if self.state[d["id"]].get("present") and self.state[d["id"]].get("charging")]

    def poll_charging(self):
        """有设备在充电时，每 CHARGING_POLL 秒（60）只读这些设备，拔线以后最多一分钟就不再显示"充电中"（v0.53）。
        各设备自己的查询频率限制照样有效：BlackShark V3 Pro 5 分钟一次、BatteryHub 至少隔 60 秒、雷蛇耳机模块自己的限制。
        品牌模块是按牌子整组读的，所以同一组里没在充电的设备也会顺带读一次。"""
        charging = self.charging_devices()
        if not charging or self.demo:
            return False
        sources = {d["source"] for d in charging}
        if "protocol" in sources:
            self._poll_protocol(only={d["id"] for d in charging if d["source"] == "protocol"})
        if sources & {"family", "extra"} and self.settings["auto_families"]:
            for step in (self._poll_logitech, self._poll_razer, self._poll_simple_families, self._poll_extra_families):
                try:
                    step()
                except Exception:
                    log.exception("充电时快速读取出错：%s", step.__name__)
        if "engine" in sources and getattr(self, "engine_active", False):
            self._poll_engine()
        if "hid" in sources and self.settings["auto_hid_standard"]:
            self._poll_hid_standard()
        return True

    def _absent(self, dev):
        st = self.state[dev["id"]]
        st.update(present=False, pct=None, charging=None, stale=False, time=None, warned=False, display_text=None)
        self.__dict__.setdefault("trends", {}).pop(dev["id"], None)   # 断开期间充了电，重新连上时不能当成"正在充电"

    def force_rescan(self):
        """用户点了"立即刷新"：下一轮重新找设备，不用上次记住的结果（v1.06）。
        以前标准 HID 设备和罗技接收器隔 6 轮才重新找一次，刚打开的设备点刷新也不出来，重启程序才行。"""
        self.hid_scan_count = 0
        for entry in self.logi.values():
            entry["age"] = 0

    def poll_once(self):
        try:
            self.load_learned()
        except Exception:
            log.exception("加载学到的设备定义出错")
        self._poll_protocol()
        if self.demo:
            return
        expanded = self.settings["auto_families"] and self.settings["expanded_engine"] and self.engine.available()
        # 我们自己的 Python 品牌模块先跑；它们正在读的设备写进 BatteryHub 的忽略列表，它不会再碰（见 _poll_engine）。
        self.python_claimed = set()
        if self.settings["auto_families"]:
            for step in (self._poll_logitech, self._poll_razer, self._poll_simple_families, self._poll_extra_families):
                try:
                    step()
                except Exception:
                    log.exception("自动识别出错：%s", step.__name__)
        else:
            for dev in self.devices:
                if dev["source"] in ("family", "extra"):
                    self._absent(dev)
        self.engine_active = expanded
        if expanded:
            self._poll_engine()
        else:
            self.engine_claimed = set()
            for dev in self.devices:
                if dev["source"] == "engine":
                    self._absent(dev)
        if self.settings["auto_bluetooth"]:
            self._poll_bluetooth()
        if self.settings["auto_families"]:
            self._poll_xinput()     # BatteryHub 或蓝牙已经读到真实百分比的手柄，这里不重复
            try:
                self._poll_headsetcontrol()
            except Exception:
                log.exception("HeadsetControl 补充读取失败")
        else:
            self.headset_claimed.clear()
            for dev in self.devices:
                if dev["source"] == "family":
                    self._absent(dev)
        if self.settings["auto_hid_standard"]:
            self._poll_hid_standard()
        try:
            self._poll_manual()
        except Exception:
            log.exception("手动估算电量出错")

    def _poll_engine(self):
        # 我们自己在读的设备（品牌模块、抓包配置、HeadsetControl、HID 标准电量）都让它跳过，免得重复显示
        mine = (self.configured_vidpid | getattr(self, "python_claimed", set()) | self.headset_claimed
                | {(d["vid"], d["pid"]) for d in self.hid_devices.values()})
        try:
            rows, fresh = self.engine.poll(mine)
        except Exception as error:
            log.warning("BatteryHub：%s", error)
            rows, fresh = None, False
        if rows is None:
            for dev in self.devices:
                if dev["source"] == "engine":
                    st = self.state[dev["id"]]
                    st["stale"], st["note"] = True, bi("BatteryHub 这次没有运行或出错；保留上次读数",
                                                       "BatteryHub didn't run this time; keeping the last reading")
            return
        if not fresh:
            return
        seen = set()
        for row in rows:
            ids = {"vid": row.get("vid", ""), "pid": row.get("pid", "")}   # 猜出来的接收器，猜不出是空
            dev = {"id": row["id"], "name": row["name"], "kind": row["kind"], "chip": False,
                   "source": "engine", "via": row["via"], **ids}
            self._add(dev)
            dev = next(d for d in self.devices if d["id"] == row["id"])
            dev.update(name=row["name"], kind=row["kind"], via=row["via"])
            if ids["vid"]:
                dev.update(ids)
            dev["xbox"] = row["key"].lower().startswith("xbox:")
            seen.add(dev["id"])
            st = self.state[dev["id"]]
            st["present"] = True
            st["display_text"] = st["level"] = None
            if row["stale"]:
                self._record(dev, None, None)
                st["note"] = bi("设备暂时没有回应（可能在休眠）；显示上次读数", "No reply for now (probably asleep); showing the last reading")
            elif not row["connected"]:
                st.update(pct=None, charging=None, stale=False, time=None,
                          note=bi("接收器已连接，设备离线", "Receiver connected, device off"))
            elif row["asleep"]:
                self._record(dev, None, None)
                st["note"] = bi("设备休眠；等待下次有效电量", "Asleep; waiting for the next reading")
            elif row["pct"] is not None:
                self._record(dev, row["pct"], row["charging"])
            elif row["level_text"]:
                label = level_text(row["level_text"])[:16]      # 档位存英文代码，显示时才翻译
                st.update(pct=None, charging=row["charging"], stale=False, display_text=label, level=row["level_text"],
                          note=bi(f"电量档位：{LEVELS.get(row['level_text'], (label, label))[0]}（设备未提供精确百分比）",
                                  f"Level: {LEVELS.get(row['level_text'], (label, label))[1]} (no exact percentage from the device)"),
                          time=time.strftime("%H:%M"))
            elif row["charging"]:
                st.update(pct=None, charging=True, stale=False, time=time.strftime("%H:%M"),
                          note=bi("充电中；设备未提供可靠百分比", "Charging; no reliable percentage from the device"))
            else:
                self._record(dev, None, None)
                st["note"] = row["detail"] or bi("设备休眠或尚未收到有效电量", "Asleep or no valid reading yet")
        for dev in self.devices:
            if dev["source"] == "engine" and dev["id"] not in seen:
                self._absent(dev)

    def _absent_prefix(self, prefixes, seen):
        for dev in self.devices:
            if dev["id"].startswith(prefixes) and dev["id"] not in seen:
                self._absent(dev)

    def _poll_simple_families(self):
        from core import pulsar_family
        from core.families import SIMPLE, simple_modules
        pulsar_family.chip_enabled = self.settings["auto_chip"]
        from core.families import extra_vidpids
        # 已经有专门模块的设备，不让芯片方案识别再去试
        self._poll_modules(simple_modules(), SIMPLE, "family", self.configured_vidpid | extra_vidpids())

    def _poll_extra_families(self):
        """扩展引擎没覆盖、我们自己实现的设备（core/families.py 的 EXTRA）。引擎开不开都运行。"""
        from core.families import EXTRA, extra_modules
        self._poll_modules(extra_modules(), EXTRA, "extra")

    def _poll_modules(self, modules, names, source, skip=None):
        seen = set()
        skip = self.configured_vidpid if skip is None else skip
        for mod in modules:
            try:
                found = mod.discover(skip)
            except Exception:
                log.exception("扫描 %s 出错", mod.__name__)
                continue
            for obj in found:
                old = self.family_objs.get(obj.id)
                same = old and [i["path"] for i in old.infos] == [i["path"] for i in obj.infos]
                obj = old if same else obj  # 保留上次找到的可用集合
                self.family_objs[obj.id] = obj
                dev = self._family_device(obj.id, obj.name, obj.kind, source)
                dev["vid"], dev["pid"] = obj.vid, obj.pid
                self._claim(obj.vid, obj.pid)
                dev["chip"] = bool(getattr(obj, "chip", False))
                seen.add(obj.id)
                self.state[dev["id"]]["present"] = True
                try:
                    pct, charging = obj.read()
                except Exception:
                    log.exception("读取 %s 出错", obj.name)
                    pct, charging = None, None
                dev["name"], dev["kind"] = obj.name, obj.kind   # 有的模块读到回复后才知道具体型号
                self._record(dev, pct, charging)
        self._absent_prefix(tuple(f"{name}:" for name in names), seen)

    def _poll_xinput(self):
        from core import xbox_xinput
        seen = set()
        # 已经有真实百分比的 Xbox 手柄（BatteryHub 读的 Windows 电池报告，或者蓝牙电量）：不再加一行只有四档的（v1.06）
        precise = any(self.state[d["id"]]["present"] and self.state[d["id"]]["pct"] is not None
                      and (d.get("xbox") or (d["source"] == "bluetooth" and "xbox" in d["name"].lower()))
                      for d in self.devices)
        for x in xbox_xinput.scan():
            if precise and x["kind"] == "gamepad":
                continue
            dev = self._family_device(x["id"], x["name"], x["kind"])
            dev["name"] = x["name"]     # 名字带语言（"Xbox 手柄 1" / "Xbox controller 1"），每轮更新
            seen.add(dev["id"])
            self.state[dev["id"]]["present"] = True
            self._record(dev, x["pct"])
        self._absent_prefix(("xinput:",), seen)

    def _poll_headsetcontrol(self):
        from core import headsetcontrol
        from core.families import known_vidpids
        skip = self.configured_vidpid | self.engine_claimed | known_vidpids()
        skip |= {(d["vid"], d["pid"]) for d in self.devices
                 if d["source"] == "family" and not d["id"].startswith("headsetcontrol:")}
        found = headsetcontrol.scan(excluded=skip)
        self.headset_claimed = set()
        if found is None:  # 没装 HeadsetControl
            self._absent_prefix(("headsetcontrol:",), set())
            return
        seen = set()
        for h in found:
            if (h["vid"], h["pid"]) in self.configured_vidpid:
                continue
            self.headset_claimed.add((h["vid"], h["pid"]))
            dev = self._family_device(h["id"], h["name"], "headset")
            dev["vid"], dev["pid"] = h["vid"], h["pid"]
            seen.add(dev["id"])
            if h["connected"]:
                self.state[dev["id"]]["present"] = True
                self._record(dev, h["pct"], h["charging"])
            else:
                self._absent(dev)
        self._absent_prefix(("headsetcontrol:",), seen)

    def _claim(self, vid, pid):
        """这个设备由我们自己的 Python 代码读，扩展引擎不要再碰它。"""
        self.__dict__.setdefault("python_claimed", set()).add((vid, pid))

    def _family_device(self, dev_id, name, kind, source="family"):
        self._add({"id": dev_id, "name": name, "kind": kind, "source": source, "vid": "", "pid": ""})
        return next(d for d in self.devices if d["id"] == dev_id)

    def _poll_logitech(self):
        from core import logitech_hidpp as lg
        try:
            present = lg.present_receivers()
        except Exception:
            present = {}
        for pid in list(self.logi):
            if pid not in present:  # 接收器拔掉了
                self.logi.pop(pid)["rx"].close()
        seen = set()
        for pid, infos in present.items():
            entry = self.logi.get(pid)
            try:
                if entry is None:
                    entry = self.logi[pid] = {"rx": lg.Receiver(pid, infos), "devices": [], "age": 0}
                if not entry["devices"] or entry["age"] % self.HID_RESCAN_EVERY == 0:
                    entry["devices"] = entry["rx"].discover()
                entry["age"] += 1
                self._claim(lg.VID, pid)
                for d in entry["devices"]:
                    dev = self._family_device(f"logi:{pid}:{d['index']}", d["name"], d["kind"])
                    dev["vid"], dev["pid"] = lg.VID, pid
                    seen.add(dev["id"])
                    self.state[dev["id"]]["present"] = True
                    pct, charging = entry["rx"].read(d)
                    self._record(dev, pct, charging)
            except Exception:
                log.exception("读取 Logitech 接收器 %s 出错", pid)
                bad = self.logi.pop(pid, None)
                if bad:
                    bad["rx"].close()  # 下一轮重新打开
        for dev in self.devices:
            if dev["id"].startswith("logi:") and dev["id"] not in seen:
                self._absent(dev)

    def _poll_razer(self):
        from core import razer_mouse as rz
        try:
            present = rz.present_models(self.configured_vidpid)
        except Exception:
            present = {}
        for pid in list(self.razers):
            if pid not in present:
                self.razers.pop(pid)
        for pid, infos in present.items():
            self._claim(rz.VID, pid)
            mouse = self.razers.setdefault(pid, rz.RazerMouse(pid, infos))
            dev = self._family_device(f"razer:{pid}", mouse.name, mouse.kind)
            dev["vid"], dev["pid"] = rz.VID, pid
            self.state[dev["id"]]["present"] = True
            try:
                pct, charging = mouse.read()
            except Exception:
                log.exception("读取 %s 出错", mouse.name)
                pct, charging = None, None
            self._record(dev, pct, charging)
        for dev in self.devices:
            if dev["id"].startswith("razer:") and dev["id"][6:] not in present:
                self._absent(dev)

    def _poll_protocol(self, only=None):
        """only：只读这些设备 id（充电时的快速读取用），None = 全部。"""
        from core.safe_hid import is_present
        for dev in self.devices:
            if dev["source"] != "protocol" or (only is not None and dev["id"] not in only):
                continue
            st = self.state[dev["id"]]
            if not self.demo:
                try:
                    st["present"] = is_present(dev)
                except Exception:
                    st["present"] = False
                if not st["present"]:  # 接收器没插：清掉旧读数，不显示
                    self._absent(dev)
                    continue
            reader = self.readers.get(dev["id"])
            if reader is None:
                continue
            # Refresh reuses the V3 Pro reading for five minutes, even after a failed query.
            if not self.demo and (dev["vid"], dev["pid"]) == ("1532", "0577"):
                now = time.monotonic()
                if now - self._protocol_last.get(dev["id"], -300) < 300:
                    continue
                self._protocol_last[dev["id"]] = now
            try:
                pct, charging = reader.read_percent()
            except Exception:  # 单个设备出错不影响其他设备
                pct, charging = None, None
                log.exception("读取 %s 出错", dev["name"])
            self._record(dev, pct, charging)

    def _poll_bluetooth(self):
        from core import bluetooth
        try:
            found = bluetooth.scan()
        except Exception:
            log.exception("读取蓝牙电量出错")
            return
        self._apply_bluetooth(found)

    def watch_bluetooth(self):
        """每隔几秒看一眼蓝牙设备有没有变（刚连上、断开、电量变了），变了马上更新，不用等下一轮读取（v1.06）。
        只读 Windows 已有的属性，不和设备通信。返回有没有更新。"""
        if self.demo or not self.settings["auto_bluetooth"]:
            return False
        from core import bluetooth
        found = bluetooth.quick_scan()
        if found is None or self._bt_signature(found) == getattr(self, "bt_seen", None):
            return False
        self._apply_bluetooth(found)
        return True

    @staticmethod
    def _bt_signature(found):
        return sorted((b["id"], b["name"], b["pct"], b["connected"]) for b in found)

    def _apply_bluetooth(self, found):
        self.bt_seen = self._bt_signature(found)
        seen = set()
        for b in found:
            dev = {"id": b["id"], "name": b["name"], "kind": b["kind"], "source": "bluetooth",
                   "vid": "", "pid": ""}
            self._add(dev)
            dev = next(d for d in self.devices if d["id"] == b["id"])
            seen.add(dev["id"])
            if b["connected"]:
                self.state[dev["id"]]["present"] = True
                self._record(dev, b["pct"])
            else:
                self._absent(dev)
        for dev in self.devices:
            if dev["source"] == "bluetooth" and dev["id"] not in seen:
                self._absent(dev)

    def _poll_hid_standard(self):
        from core import hid_standard
        try:
            paths = sorted(str(i["path"]) for i in hid_standard.hid.enumerate()) if hid_standard.hid else []
        except Exception:
            paths = []
        if paths != self.hid_paths or self.engine_active or self.hid_scan_count % self.HID_RESCAN_EVERY == 0:
            try:
                from core.families import known_vidpids
                skip = set(self.configured_vidpid) | known_vidpids() | self.engine_claimed | self.headset_claimed
                self.hid_devices = {d["id"]: d for d in hid_standard.scan(skip)}
            except Exception:
                log.exception("扫描标准 HID 电量设备出错")
            self.hid_paths = paths
        self.hid_scan_count += 1
        for hdev in self.hid_devices.values():
            dev = {"id": hdev["id"], "name": hdev["name"], "kind": hdev["kind"], "source": "hid",
                   "vid": hdev["vid"], "pid": hdev["pid"]}
            self._add(dev)
            dev = next(d for d in self.devices if d["id"] == hdev["id"])
            self.state[dev["id"]]["present"] = True
            self._record(dev, hid_standard.read(hdev))
        for dev in self.devices:
            if dev["source"] == "hid" and dev["id"] not in self.hid_devices:
                self._absent(dev)

    def name(self, dev):
        """显示用的名字：用户在设置窗口改过名字就用改过的。"""
        return self.settings["names"].get(dev["id"]) or builtin_name(dev)

    def check_low(self, dev, st):
        pct = st["pct"]
        if pct is None or st.get("stale"):
            return
        if pct <= self.low and not st["charging"] and not st["warned"]:
            st["warned"] = True
            if st.get("estimated"):
                self.notify(tr(f"{self.name(dev)} 电量 {pct}%", f"{self.name(dev)} at {pct}%"),
                            tr("电量低，记得充电。充完在设置里点“已充满”", "Battery low, time to charge. Click Fully charged in settings afterwards"))
            else:
                self.notify(tr(f"{self.name(dev)} 电量 {pct}%", f"{self.name(dev)} at {pct}%"),
                            tr("电量低，记得充电", "Battery low, time to charge"))
        elif pct >= self.low + 5 or st["charging"]:
            st["warned"] = False  # 回升后重新允许提醒，避免在阈值附近反复弹窗

    def widget_items(self):
        """任务栏电量条的内容：(设备类型, 电量, 是否旧读数, 是否低电量, 充电状态)。还没读到过的设备不显示。
        充电状态：True 充电中，"guess" 按电量上升推断，None 不在充电或不知道。充电时不标红。"""
        items = []
        if not self.settings["taskbar_widget"]:
            return items
        style = self.settings.get("tray_icon_style", "plain")
        for dev in self.devices:
            st = self.state[dev["id"]]
            if self.on_taskbar(dev) and (st["pct"] is not None or st.get("display_text")):
                stale = bool(st.get("stale"))
                shown_value = st["pct"] if st["pct"] is not None else st["display_text"]
                low = st["pct"] <= self.low if st["pct"] is not None else st.get("level") in LOW_LEVELS
                charging = ("guess" if st.get("charging_guess") else True) if st["charging"] else None
                items.append((dev.get("kind", "mouse"), shown_value, stale, low and not stale and not charging, charging, style))
        return items

    def desktop_items(self):
        """桌面卡片的内容：(设备类型, 名字, 电量或档位, 是否旧读数, 是否低电量, 充电状态)。"""
        if not self.settings.get("desktop_widget"):
            return []
        names = {dev["id"]: self.name(dev) for dev in self.devices}
        out = []
        for dev in self.devices:
            st = self.state[dev["id"]]
            if self.on_desktop(dev):
                stale = bool(st.get("stale"))
                value = st["pct"] if st["pct"] is not None else st["display_text"]
                low = st["pct"] <= self.low if st["pct"] is not None else st.get("level") in LOW_LEVELS
                charging = ("guess" if st.get("charging_guess") else True) if st["charging"] else None
                name = names[dev["id"]]
                out.append((dev.get("kind", "mouse"), name, value, stale,
                            low and not stale and not charging, charging))
        return out

    def on_taskbar(self, dev):
        """这台设备在不在任务栏电量条上（v1.02：在电量面板里点它切换）。"""
        return self.shown(dev) and dev["id"] not in self.settings.get("taskbar_hidden", [])

    def on_desktop(self, dev):
        """这台设备有没有显示在桌面卡片上（v1.02：可以只从桌面卡片上拿掉，面板里还在）。"""
        st = self.state[dev["id"]]
        return (bool(self.settings.get("desktop_widget")) and self.shown(dev)
                and dev["id"] not in self.settings.get("desktop_hidden", [])
                and (st["pct"] is not None or bool(st.get("display_text"))))

    def _card_item(self, dev):
        """桌面卡片 / 面板一行要的 (类型, 名字, 电量或档位, 是否旧读数, 是否低电量, 充电状态)。"""
        st = self.state[dev["id"]]
        stale = bool(st.get("stale"))
        if st["pct"] is not None:
            value, low = st["pct"], st["pct"] <= self.low
        elif st.get("display_text"):
            value, low = st["display_text"], st.get("level") in LOW_LEVELS
        else:
            value, low = "--", False
        charging = ("guess" if st.get("charging_guess") else True) if st["charging"] else None
        return (dev.get("kind", "mouse"), self.name(dev), value, stale, low and not stale and not charging, charging)

    def panel_rows(self):
        """托盘面板的行（v1.02）：在桌面卡片上的设备排前面（顺序和桌面一样，飞进去不会交叉），其余的排后面。"""
        bar = bool(self.settings.get("taskbar_widget"))
        rows = [{"id": dev["id"], "item": self._card_item(dev), "pinned": bar and self.on_taskbar(dev),
                 "on_desktop": self.on_desktop(dev)}
                for dev in self.devices if self.shown(dev)]
        return [r for r in rows if r["on_desktop"]] + [r for r in rows if not r["on_desktop"]]

    def panel_action(self, action, dev_id):
        """面板上点了什么（面板窗口线程里调用）。"""
        if action == "pin":
            # 点一台设备 = 把它放进 / 拿出任务栏电量条（托盘左边显示电量的那一条）
            # v1.03：桌面卡片跟着一起放进 / 拿出（以前只动任务栏，点成深色后桌面卡片还在）
            hidden = set(self.settings.get("taskbar_hidden", []))
            desk_hidden = set(self.settings.get("desktop_hidden", []))
            changes = {}
            if not self.settings.get("taskbar_widget"):    # 电量条整个关着：点了就打开，只放这一台
                hidden = {d["id"] for d in self.devices if d["id"] != dev_id}
                changes["taskbar_widget"] = True
                desk_hidden.discard(dev_id)
            elif dev_id in hidden:                          # 放回去
                hidden.discard(dev_id)
                desk_hidden.discard(dev_id)
            else:                                           # 拿出来
                hidden.add(dev_id)
                desk_hidden.add(dev_id)
            changes["taskbar_hidden"] = sorted(hidden)
            changes["desktop_hidden"] = sorted(desk_hidden)
            self.settings.update(changes)
            try:
                from core.settings import save_settings
                saved = save_settings(dict(load_settings(), **changes))
                self.settings_time = settings_mtime()      # 自己写的，不用再整个重读一遍
                self.settings["taskbar_hidden"] = saved["taskbar_hidden"]
                self.settings["desktop_hidden"] = saved.get("desktop_hidden", changes["desktop_hidden"])
            except OSError:
                log.exception("保存任务栏设备失败")
            self.ensure_widget()
            if self.widget:
                self.widget.refresh()
            if getattr(self, "desktop", None):
                self.desktop.refresh()
            if getattr(self, "panel", None):
                self.panel.refresh()
        elif action == "refresh":
            self.wake.set()
        elif action == "settings":
            self.open_settings()

    def toggle_panel(self):
        if self.panel and self.panel.ok:
            self.panel.toggle()
        else:                       # 面板窗口没起来（不是 Windows、创建失败）：和以前一样直接开设置
            self.open_settings()

    def lowest(self):
        values = [self.state[d["id"]]["pct"] for d in self.devices
                  if self.shown(d) and self.state[d["id"]]["pct"] is not None]
        return min(values) if values else None

    def line(self, dev):
        st = self.state[dev["id"]]
        if st["pct"] is None:
            return f"{self.name(dev)}{tr('：', ': ')}{loc(st['note']) or tr('读取中…', 'Reading…')}"
        text = f"{self.name(dev)}{tr('：', ': ')}{st['pct']}%" + ((tr("（可能在充电）", " (probably charging)") if st.get("charging_guess")
                                                              else tr("（充电中）", " (charging)"))
                                                    if st["charging"] else "")
        if st.get("stale") and not st.get("estimated"):
            text += tr(f"（{st['time']} 读数，设备休眠中）", f" (from {st['time']}, asleep)")
        return text

    # ---------- 托盘 ----------
    def notify(self, title, message):
        log.info("通知：%s %s", title, message)
        if self.icon is not None:
            try:
                self.icon.notify(message, title)
            except Exception:
                log.exception("通知发送失败")

    def refresh_icon(self):
        if self.icon is None:
            return
        self.icon.icon = make_icon(self.lowest(), self.low)
        tip = "\n".join(self.line(d) for d in self.devices if self.shown(d)) or tr("没有检测到设备", "No devices found")
        self.icon.title = tip[:120]  # Windows 托盘提示有长度上限
        self.icon.update_menu()
        if self.widget:
            self.widget.refresh()
        if self.desktop:
            self.desktop.refresh()
        if getattr(self, "panel", None):
            self.panel.refresh()

    def save_state(self):
        """给设置窗口看的当前状态。"""
        rows = []
        for dev in self.devices:
            st = self.state[dev["id"]]
            rows.append({"id": dev["id"], "name": dev["name"] if dev["source"] in BUILTIN_NAME_SOURCES else builtin_name(dev), "chip": bool(dev.get("chip")),
                         "kind": dev.get("kind", "mouse"),
                         "source": dev["source"], "origin": dev.get("origin", ""),
                         "driver": dev.get("driver", ""), "via": dev.get("via", ""),
                         "vid": dev["vid"], "pid": dev["pid"], "ready": dev["ready"],
                         "present": bool(st["present"]), "pct": st["pct"],
                         "charging": st["charging"], "charging_guess": bool(st.get("charging_guess")),
                         "estimated": bool(st.get("estimated")),
                         "stale": bool(st.get("stale")),
                         "time": st.get("time"), "note": st["note"], "display_text": st.get("display_text")})
        try:
            write_state(rows)
        except OSError:
            log.exception("写 state.json 失败")
        readings = {d["id"]: {"pct": self.state[d["id"]]["pct"], "charging": self.state[d["id"]]["charging"],
                              "at": self.state[d["id"]]["at"]}
                    for d in self.devices
                    if self.state[d["id"]]["pct"] is not None and self.state[d["id"]].get("at")}
        if readings != self.__dict__.setdefault("saved_readings", {}):
            from core import last_readings
            if last_readings.save(readings):
                self.saved_readings = readings

    def ensure_widget(self):
        if self.settings["taskbar_widget"] and self.widget is None:
            self.widget = TaskbarWidget(self.widget_items)
            if not self.widget.start():
                log.warning("任务栏电量显示没有启动，只用托盘图标")
        if self.settings.get("desktop_widget") and self.desktop is None:
            self.desktop = DesktopWidget(self.desktop_items, motion=lambda: self.settings.get("charge_animation", True))
            if not self.desktop.start():
                log.warning("桌面电量卡片没有启动")
        if self.panel is None:
            self.panel = TrayPanel(self.panel_rows, self.panel_action, self.desktop,
                                   animate=lambda: self.settings.get("panel_animation", True))
            if not self.panel.start():
                log.warning("托盘面板没有启动，左键还是打开设置")
        elif self.panel.desktop is not self.desktop:
            self.panel.desktop = self.desktop

    def loop(self, icon):
        icon.visible = True
        self.ensure_widget()
        next_poll = next_fast = next_bt = 0.0
        first = True
        while not self.stop.is_set():
            if settings_mtime() != self.settings_time:  # 设置窗口改了设置
                old_lang = lang()
                self.apply_settings()
                if lang() != old_lang:
                    next_poll = 0.0     # 换了语言：马上重读一轮，菜单里设备的状态说明也换成新语言
                log.info("设置已更新：%s", self.settings)
                self.ensure_widget()
                self.refresh_icon()
                self.save_state()
            if time.monotonic() >= next_poll:
                self.poll_once()
                self.refresh_icon()
                self.save_state()
                next_poll = time.monotonic() + self.settings["poll_seconds"]
                next_fast = time.monotonic() + CHARGING_POLL
                if first:
                    first = False
                    self.startup_notice()
            elif time.monotonic() >= next_fast and self.settings["poll_seconds"] > CHARGING_POLL:
                next_fast = time.monotonic() + CHARGING_POLL
                if self.poll_charging():        # 有设备在充电：只读它们，拔线以后很快就变回来
                    self.refresh_icon()
                    self.save_state()
            if time.monotonic() >= next_bt:
                next_bt = time.monotonic() + BLUETOOTH_WATCH
                try:
                    if self.watch_bluetooth():
                        self.refresh_icon()
                        self.save_state()
                except Exception:
                    log.exception("检查蓝牙设备出错")
            if self.wake.wait(2):  # 每 2 秒检查一次设置有没有变；"立即刷新"会提前叫醒
                self.wake.clear()
                if self.stop.is_set():
                    return
                self.force_rescan()
                next_poll = 0.0

    def startup_notice(self):
        """第一轮读完后弹一条通知，让用户知道程序已经在运行、读到了什么。"""
        found = [d for d in self.devices if self.shown(d)]
        readable = [d for d in found if self.state[d["id"]]["pct"] is not None]
        if readable:
            msg = tr("；", "; ").join(self.line(d) for d in readable)
        elif found:
            msg = tr("检测到设备，但还没读到电量（设备可能在休眠，动一下鼠标后右键 → 立即刷新）",
                     "Devices found, but no battery reading yet (they may be asleep: move the mouse, then right-click → Refresh now)")
        else:
            msg = tr("没有检测到支持的设备。图标在任务栏 ^ 折叠区里，右键 → 设置… 可以查看已插入的设备。",
                     "No supported devices found. The icon is in the taskbar's ^ overflow; right-click it → Settings… to see what's plugged in.")
        self.notify(tr("BatterySenti 已启动", "BatterySenti is running"), msg)

    def open_settings(self):
        from core.paths import launch
        launch("window")

    def menu_items(self):
        import pystray
        for dev in list(self.devices):
            if self.shown(dev):
                yield pystray.MenuItem(self.line(dev), None, enabled=False)
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem(tr("电量面板", "Battery panel"), lambda: self.toggle_panel(), default=True)  # 左键 = 这一项
        yield pystray.MenuItem(tr("设置…", "Settings…"), lambda: self.open_settings())
        yield pystray.MenuItem(tr("立即刷新", "Refresh now"), lambda: self.wake.set())
        yield pystray.MenuItem(tr("退出", "Quit"), self.quit)

    def run_tray(self):
        import pystray

        self.icon = pystray.Icon("battery_tray", make_icon(None), tr("电量读取中…", "Reading battery…"),
                                 menu=pystray.Menu(self.menu_items))
        write_pid()
        self.icon.run(setup=lambda icon: (
            threading.Thread(target=self.loop, args=(icon,), daemon=True).start(),
            threading.Thread(target=self.watch_commands, daemon=True).start()))

    def watch_commands(self):
        """设置窗口发来的命令（退出 / 立即刷新）由这个线程每半秒看一次，马上处理（v0.56）。
        以前放在读电量的循环里，读电量卡住时（BatteryHub 最长等 60 秒）退出命令要等很久，超过 30 秒还会作废。"""
        seen = settings_mtime()
        while not self.stop.is_set():
            # 语言改了马上换菜单（v0.60）：完整的设置由读电量的循环应用，但它可能正卡在一次读取上（最长约 60 秒）
            mtime = settings_mtime()
            if mtime != seen:
                seen = mtime
                try:
                    new = load_settings().get("language", "auto")
                    old = lang()
                    if set_language(new) != old and self.icon is not None:
                        self.icon.update_menu()
                except Exception:
                    log.exception("切换托盘菜单语言失败")
            cmd = take_command()
            if cmd == "quit":
                log.info("设置窗口要求退出")
                self.quit()
                return
            if cmd == "refresh":
                self.wake.set()
            self.stop.wait(0.5)

    def quit(self):
        log.info("正在退出")
        # 兜底：读电量的线程可能正卡在外部程序上（BatteryHub、PowerShell），5 秒内没退干净就直接结束进程
        guard = threading.Timer(5, lambda: os._exit(0))
        guard.daemon = True         # 正常退出时不用等它；只有进程真的卡住没退时它才会动手
        guard.start()
        try:
            if self.widget:
                self.widget.stop()
            if self.desktop:
                self.desktop.stop()
            if getattr(self, "panel", None):
                self.panel.stop()
        finally:
            self.stop.set()
            self.wake.set()
            self.icon.stop()


_instance_lock = None


def already_running():
    """用一个系统级的"互斥体"标记程序正在运行。第二个副本发现它已存在，就直接退出。"""
    global _instance_lock
    if sys.platform != "win32":
        return False
    import ctypes
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _instance_lock = kernel32.CreateMutexW(None, False, "Local\\BatteryTrayApp_SingleInstance")
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def widget_test():
    """把假数据显示在任务栏上 15 秒，并打印定位信息，方便排查。不碰任何设备。"""
    log.addHandler(logging.StreamHandler(sys.stdout))
    w = TaskbarWidget(lambda: [("headset", 16, False, True), ("mouse", 90, False, False, True),
                               ("mouse", 80, True, False), ("keyboard", 55, False, False, "guess")])
    t0 = time.monotonic()

    def cards():
        # 第 4 秒 ZOWIE 开始充电、第 10 秒停止，用来看充电的过渡动画和等高线
        zowie_charging = 4 <= time.monotonic() - t0 < 10
        return [("headset", "Razer BlackShark V3 Pro", 16, False, True, None),
                ("mouse", "VAXEE NP-01S V3", 90, False, False, True),
                ("mouse", "ZOWIE DW", 80, False, False, True if zowie_charging else None),
                ("keyboard", "一个名字特别长的无线键盘接收器", 55, True, False, None)]
    d = DesktopWidget(cards)
    d.start()
    print("桌面卡片：", d.info or "没有启动（原因见 logs\\battery.log）")
    if not w.start():
        print("任务栏电量显示启动失败，原因见上面的提示，或 logs\\battery.log")
        d.stop()
        return 1
    print("已显示在任务栏托盘区左边（假数据：耳机 16% 红色、鼠标 90%、鼠标 80% 变暗），15 秒后退出")
    for k, v in w.info.items():
        print(f"  {k}: {v}")
    print("桌面卡片：第 4 秒 ZOWIE DW 开始充电（黄色擦过 + 等高线），第 10 秒停止（等高线淡出）。按 Win+D 看桌面")
    for _ in range(15):
        time.sleep(1)
        d.refresh()         # 正式运行时每轮读取后刷新；这里每秒刷新一次，好看到状态变化
    w.stop()
    d.stop()
    time.sleep(0.5)
    return 0


CHARGING_POLL = 60         # 有设备在充电时，每 60 秒单独读一次这些设备（v0.53 是 15 秒，v0.54 用户改成和 BatteryHub 一样一分钟一次）
BLUETOOTH_WATCH = 10     # 隔多少秒看一眼蓝牙设备有没有变（v1.06）
GUESS_TIMEOUT = 600        # 按电量上升推断的"可能在充电"：10 分钟没再涨就取消

# 名字写在程序里的来源（品牌协议、BatteryHub、HID 标准电量）：中英文界面都只显示品牌 + 型号（英文），
# 不带“系列”“（有线）”这类中文词（v1.02，用户定：鼠标名字基本都是英文，直接用）。
# 蓝牙名字来自 Windows，手动估算和学到的设备名字是用户自己起的，这些都不换。
BUILTIN_NAME_SOURCES = ("family", "extra", "engine", "hid")


def builtin_name(dev):
    """设备的显示名（没算用户改名）：程序里写的名字一律用英文版；devices.json 的设备按语言用 name / name_en。"""
    if dev.get("source") in BUILTIN_NAME_SOURCES:
        return name_en(dev["name"])
    return tr(dev["name"], dev.get("name_en") or dev["name"])


SOURCE_NAMES = {"community": "共享适配", "protocol": "抓包配置", "bluetooth": "蓝牙", "hid": "HID 标准电量", "family": "品牌协议", "extra": "品牌协议", "engine": "BatteryHub", "manual": "手动估算", "learned": "抓包学习"}


VERSION = "v1.06"


def environment_ok():
    """打印版本、Python、hidapi 状态（v10.1 另一个对话里加的诊断）。hidapi 有问题时返回 False。"""
    print(f"程序版本 {VERSION}    Python {sys.version.split()[0]}    {sys.executable}")
    try:
        import hid
        hid.enumerate
        hid.device
    except ImportError:
        print("[X] hidapi 没有安装，读不了任何 2.4G 设备。请双击 start.bat，或运行：")
        print(f'    "{sys.executable}" -m pip install hidapi')
        return False
    except AttributeError:
        print("[X] 装的是另一个叫 hid 的包，不是 hidapi。请运行：")
        print(f'    "{sys.executable}" -m pip uninstall -y hid')
        print(f'    "{sys.executable}" -m pip install hidapi')
        return False
    try:
        n = len(hid.enumerate())
    except Exception as e:
        print(f"[X] 枚举 HID 设备失败：{e}")
        return False
    print(f"hidapi 正常，枚举到 {n} 个 HID 集合")
    return True


def synapse_running():
    """看雷蛇 Synapse 有没有在运行（只用来在报告里提示，不影响读取）。"""
    if sys.platform != "win32":
        return False
    import subprocess
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace",
                             timeout=10, creationflags=0x08000000).stdout.lower()
    except Exception:
        return False
    return "razer synapse" in out or "razerappengine" in out or "razer central" in out


def once_report(mon):
    """check.bat 用：读一次，并把识别过程和电脑上插着的设备都列出来，方便远程排查。"""
    if not environment_ok():
        return 1
    print()
    errors = []

    class Collect(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.WARNING:
                errors.append(record.getMessage() + (f"（{record.exc_info[1]}）" if record.exc_info else ""))

    log.addHandler(Collect())
    try:
        mon.poll_once()
    finally:
        pass

    print("=== 识别到的设备 ===")
    shown = [d for d in mon.devices if mon.state[d["id"]]["present"]]
    for dev in shown:
        src = dev.get("origin") or dev["source"]
        print(f"  [{SOURCE_NAMES.get(src, src)}] {mon.line(dev)}")
    if not shown:
        print("  （没有）")

    print("\n=== 各识别方式的结果 ===")
    from core import headsetcontrol
    from core.batteryhub import executable
    print(f"  BatteryHub：{executable() or '没有找到（运行 start.bat 会自动下载）'}；启用={mon.engine_active}，"
          f"找到 {sum(d['source'] == 'engine' for d in shown)} 个")
    print(f"  蓝牙电量：{'开' if mon.settings['auto_bluetooth'] else '关'}，"
          f"找到 {sum(d['source'] == 'bluetooth' for d in shown)} 个")
    print(f"  HID 标准电量：{'开' if mon.settings['auto_hid_standard'] else '关'}，"
          f"找到 {sum(d['source'] == 'hid' for d in shown)} 个")
    print(f"  品牌协议：{'开' if mon.settings['auto_families'] else '关'}，"
          f"找到 {sum(d['source'] in ('family', 'extra') for d in shown)} 个")
    hc = headsetcontrol.find()
    print(f"  HeadsetControl：{hc or '没有安装（只影响耳机）'}")
    print(f"  雷蛇 Synapse：{'正在运行' if synapse_running() else '没有运行'}")

    print("\n=== 认识的品牌设备（只枚举）===")
    try:
        import hid
        from core.families import known_names
        names = known_names()
        known = set(names)
        ifaces = {}
        for info in hid.enumerate():
            key = (f"{info['vendor_id']:04X}", f"{info['product_id']:04X}")
            if key in known:
                ifaces.setdefault(key, set()).add(info.get("interface_number"))
        for (vid, pid), ifs in sorted(ifaces.items()):
            print(f"  {vid}:{pid}  接口 {sorted(ifs)}  {names.get((vid, pid), '')}")
        if not ifaces:
            print("  （没有）")
    except Exception as e:
        print(f"  列不出来：{e}")

    print("\n=== 已连接但尚未获得有效电量的设备 ===")
    try:
        import hid
        from core.config import DENY_LIST
        from core.families import known_vidpids
        known = known_vidpids() | {(d["vid"], d["pid"]) for d in mon.devices if d.get("vid")}
        seen = {}
        for info in hid.enumerate():
            key = (f"{info['vendor_id']:04X}", f"{info['product_id']:04X}")
            if key in known or key in DENY_LIST:
                continue
            name = (info.get("product_string") or "").strip()
            maker = (info.get("manufacturer_string") or "").strip()
            seen.setdefault(key, " / ".join(x for x in (maker, name) if x) or "（没有名字）")
        for (vid, pid), name in sorted(seen.items()):
            print(f"  {vid}:{pid}  {name}")
        if not seen:
            print("  （没有）")
    except Exception as e:
        print(f"  列不出来：{e}")

    if errors:
        print("\n=== 识别过程中的错误 ===")
        for e in errors[:20]:
            print("  " + e)
    print("\n把这个窗口截图发给开发者即可（里面只有设备名称和型号编号）。")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="用假数据测试界面，不碰硬件")
    parser.add_argument("--once", action="store_true", help="只读一次并打印，不开托盘")
    parser.add_argument("--widget-test", action="store_true", help="用假数据测试任务栏电量显示")
    args = parser.parse_args()
    setup_logging()
    enable_dpi_awareness()
    if args.widget_test:
        return widget_test()
    if already_running():
        log.info("已经有一个在运行，这次启动直接退出")
        tell_user(tr("BatterySenti 已经在运行了。\n图标可能在任务栏右下角的 ^ 折叠区里。",
                     "BatterySenti is already running.\nThe icon may be in the taskbar's ^ overflow."))
        return 0
    mon = Monitor(demo=args.demo)
    if args.once:
        return once_report(mon)
    mon.run_tray()
    return 0


def run():
    try:
        return main()
    except SystemExit:
        raise
    except Exception as e:  # 运行中崩溃也留下记录，不再"无事发生"
        log.exception("程序崩溃")
        report_crash(e)
        return 1


if __name__ == "__main__":
    sys.exit(run())

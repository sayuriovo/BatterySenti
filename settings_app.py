"""设置窗口。托盘图标右键 → 设置…（或左键单击托盘图标）会打开它，也可以直接运行：
    pythonw settings_app.py

界面是 ui/settings.html（HTML + CSS），用 pywebview 显示，第三版换 UI 时只改这个 HTML。
平时从 app.py（打包后是 BatterySenti.exe）启动。
这个窗口不和任何设备通信：
- 设备列表只是枚举（看插了什么），不打开设备；
- 电量来自托盘程序写的 logs/state.json；
- 修改的设置写进 settings.json，托盘程序几秒内自动生效。
"""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.config import DENY_LIST, PROJECT_ROOT, load_devices  # noqa: E402
from core.paths import APP_DIR, DISPLAY_NAME, FROZEN, LOG_DIR, OLD_DISPLAY_NAMES, launch  # noqa: E402
from core.i18n import lang as current_lang, name_en, set_language, tr  # noqa: E402
from core.settings import (get_autostart, load_settings, read_state,  # noqa: E402
                           save_settings, send_command, set_autostart)

TITLE = ("BatterySenti · 设置", "BatterySenti · Settings")
TRAY_MUTEX = "Local\\BatteryTrayApp_SingleInstance"
SETTINGS_MUTEX = "Local\\BatteryTraySettings_SingleInstance"
WIRELESS_HINT = re.compile(r"wireless|dongle|receiver|2\.4|无线|接收器|hyperspeed|lightspeed", re.I)
HEADSET_HINT = re.compile(r"headset|headphone|earphone|earbud|buds|耳机|arctis|blackshark|kraken|barracuda|hyperx cloud", re.I)
# 设备向系统声明的 HID 用途（usage page / usage）里，这些说明它是外设：鼠标、键盘、手柄、摇杆、多轴控制器、指点设备、
# 电话类（耳机的接听键）、数位板。只枚举就能看到，不和设备通信。
PERIPHERAL_USAGES = {(0x01, 0x01), (0x01, 0x02), (0x01, 0x04), (0x01, 0x05), (0x01, 0x06), (0x01, 0x08)}
PERIPHERAL_PAGES = {0x0B, 0x0D}


def is_peripheral(usages, name):
    """是不是外设（v0.55）："其他设备"里只列外设，灯光控制器、电源（UPS）、传感器、主板上的厂商设备这类不列。
    usages：这个设备所有 HID 集合的 (usage page, usage)。名字像无线接收器或耳机的也算（有的耳机接收器只声明了音量键）。
    系统没给用途信息时当作外设（宁可多列，不要漏掉）。"""
    if not usages or all(p == 0 for p, _ in usages):
        return True
    if any(u in PERIPHERAL_USAGES or u[0] in PERIPHERAL_PAGES for u in usages):
        return True
    return bool(WIRELESS_HINT.search(name) or HEADSET_HINT.search(name))


def _mutex_exists(name):
    if sys.platform != "win32":
        return False
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenMutexW.restype = ctypes.c_void_p
    h = k.OpenMutexW(0x00100000, False, name)  # SYNCHRONIZE
    if h:
        k.CloseHandle(ctypes.c_void_p(h))
        return True
    return False


def _headsetcontrol_path():
    try:
        from core.headsetcontrol import find
        return find()
    except Exception:
        return None


def _enumerate():
    try:
        import hid
        return hid.enumerate()
    except Exception:
        return []


def with_font(html):
    """把随程序带的 Saira 字体（SIL OFL，assets/fonts）塞进页面。页面是用字符串加载的，相对路径找不到文件，所以用 data URI。"""
    import base64
    font = PROJECT_ROOT / "assets" / "fonts" / "saira-latin.woff2"
    try:
        data = base64.b64encode(font.read_bytes()).decode()
    except OSError:
        return html         # 没有字体文件就用 Bahnschrift
    face = ("@font-face { font-family: 'Saira'; font-weight: 100 900; font-stretch: 50% 125%; font-display: block;"
            f" src: url(data:font/woff2;base64,{data}) format('woff2'); }}")
    return html.replace("/*SAIRA_FONT*/", face, 1)


def _learned():
    try:
        from core import capture_learn
        return capture_learn.load_all()
    except Exception:
        return []


def _guess_kind(name):
    """手动估算表单的"类型"默认值：按名字猜，猜不出来就是鼠标。"""
    low = name.lower()
    for words, kind in ((("controller", "gamepad", "手柄", "xbox", "dualsense", "joy-con"), "gamepad"),
                        (("headset", "headphone", "earphone", "耳机", "buds"), "headset"),
                        (("keyboard", "键盘", "kbd"), "keyboard"),
                        (("mouse", "鼠标", "mice"), "mouse")):
        if any(w in low for w in words):
            return kind
    return "mouse"


def _version():
    try:
        from battery_tray import VERSION
        return VERSION
    except Exception:
        return ""


class Api:
    """页面里的 JavaScript 通过 window.pywebview.api.xxx() 调用这些方法。"""

    def get_data(self):
        _, devices = load_devices()
        settings = load_settings()
        language = set_language(settings["language"])
        live = {d["id"]: d for d in read_state().get("devices", [])}
        connected = {}
        for info in _enumerate():
            key = (f"{info['vendor_id']:04X}", f"{info['product_id']:04X}")
            entry = connected.setdefault(key, {"vid": key[0], "pid": key[1], "names": set(), "products": set(), "usages": set()})
            entry["usages"].add((info.get("usage_page") or 0, info.get("usage") or 0))
            if (info.get("product_string") or "").strip():
                entry["products"].add(info["product_string"].strip())
            for field in ("product_string", "manufacturer_string"):
                text = (info.get(field) or "").strip()
                if text:
                    entry["names"].add(text)

        configured = {(d["vid"], d["pid"]) for d in devices}
        try:  # 品牌协议族认识的型号也不算"未配置"
            from core.families import known_vidpids
            configured |= known_vidpids()
        except Exception:
            pass
        learned = _learned()
        learned_meta = {d["id"]: dict(d.get("learned") or {}, ready=d["ready"], problem=d["problem"]) for d in learned}
        my_devices = []
        for d in devices:
            # 抓包配置的设备只在插着时显示：devices.json 是随程序发的协议表，不代表这台电脑上有这个设备
            if (d["vid"], d["pid"]) not in connected:
                continue
            st = live.get(d["id"], {})
            my_devices.append({
                "id": d["id"], "name": tr(d["name"], d.get("name_en") or d["name"]), "kind": d.get("kind", "mouse"), "source": "protocol",
                "chip": False,
                "vidpid": f"{d['vid']}:{d['pid']}", "ready": d["ready"], "problem": d["problem"],
                "present": (d["vid"], d["pid"]) in connected,
                "pct": st.get("pct"), "charging": st.get("charging"), "charging_guess": st.get("charging_guess", False), "stale": st.get("stale", False),
                "note": st.get("note"), "display_text": st.get("display_text"), "driver": st.get("driver", ""),
                    "time": st.get("time"), "hidden": d["id"] in settings["hidden_devices"],
            })

        # 自动发现的设备（蓝牙、HID 标准电量、品牌协议族）：只在托盘程序的 state.json 里
        for st in live.values():
            if st.get("source") == "manual" and st["id"] not in settings["manual"]:
                continue    # 已经删除的估算
            if st.get("source") in ("bluetooth", "hid", "family", "extra", "engine", "manual") \
                    or st.get("origin") in ("community", "learned"):
                vidpid = f"{st['vid']}:{st['pid']}" if st.get("vid") else ""
                my_devices.append({
                    "id": st["id"], "kind": st.get("kind", "device"),
                    # 品牌协议等程序里写的名字：中英文都只显示品牌 + 型号（英文），和托盘程序一样（v1.02）
                    "name": name_en(st["name"]) if st.get("source") in ("family", "extra", "engine", "hid") else st["name"],
                    "source": st["origin"] if st.get("origin") in ("community", "learned") else st["source"],
                    "chip": bool(st.get("chip")), "vidpid": vidpid, "ready": True, "problem": None,
                    "present": bool(st.get("present")), "pct": st.get("pct"),
                    "charging": st.get("charging"), "charging_guess": st.get("charging_guess", False), "stale": st.get("stale", False),
                    "note": st.get("note"), "display_text": st.get("display_text"), "driver": st.get("driver", ""),
                    "time": st.get("time"), "hidden": st["id"] in settings["hidden_devices"],
                    "estimated": bool(st.get("estimated")),
                    "manual": settings["manual"].get(st["id"]) if st.get("source") == "manual" else None,
                    "learned": learned_meta.get(st["id"]),
                })
                if st.get("vid"):
                    configured.add((st["vid"], st["pid"]))

        for cfg in settings["manual"].values():
            configured.add((cfg["vid"], cfg["pid"]))
        configured |= {(d["vid"], d["pid"]) for d in learned if d["ready"]}
        names = settings["names"]
        for d in my_devices:   # 用户改过的名字；原名留着，改名时显示
            d["orig_name"] = d["name"]
            d["name"] = names.get(d["id"]) or d["name"]

        from core import web_drivers
        links = settings["web_driver_links"]
        for d in my_devices:   # 认牌子用原名和系统给的产品名 / 厂商名，不用用户起的名字
            vid, _, pid = d["vidpid"].partition(":")
            sys_names = " / ".join(sorted(connected.get((vid, pid), {}).get("names", ())))
            d["web_driver"] = web_drivers.match([vid], d["orig_name"] + " / " + sys_names,
                                                (vid, pid) in DENY_LIST) if links else None

        # BatteryHub 读到、但没对上是哪个接收器的设备：下面"其他设备"里的某一个可能就是它
        unmatched_hub = [st["name"] for st in live.values()
                         if st.get("source") == "engine" and st.get("present") and not st.get("vid")]
        # 同一个设备的几个接口合成一行：厂商号相同、名字（产品名 + 厂商名）完全一样，只是 PID 不同。
        # 例如有线 Xbox 手柄同时出现 045E:02FF 和 045E:0B02，名字都是 "Controller (Xbox One For Windows) / Microsoft"。
        # 没有产品名的不合并（只有厂商名看不出是不是同一个）。
        groups = {}
        for key, entry in sorted(connected.items()):
            group = (key[0], frozenset(entry["names"])) if entry["products"] else key
            groups.setdefault(group, []).append((key, entry))
        others = []
        for members in groups.values():
            keys = [k for k, _ in members]
            if any(k in configured for k in keys):
                continue    # 其中一个接口已经在"我的设备"里（读到了或者设了估算），整组都不再列
            key, entry = members[0]
            name = " / ".join(sorted(entry["names"])) or tr("（没有名字）", "(no name)")
            denied = any(k in DENY_LIST for k in keys)
            usages = set().union(*(connected[k]["usages"] for k in keys))
            others.append({
                "peripheral": is_peripheral(usages, name),
                "vidpid": f"{key[0]}:{key[1]}", "vidpids": [f"{k[0]}:{k[1]}" for k in keys], "name": name,
                "status": tr("禁止列表，不会读取", "On the do-not-touch list; never read") if denied else (
                    tr("已连接。可能就是上面由 BatteryHub 读取的 ", "Connected. Might be one read by BatteryHub above: ")
                    + tr("、", ", ").join(unmatched_hub[:3]) if unmatched_hub
                    else tr("已连接，还读不到电量", "Connected, no battery reading yet")),
                "denied": denied, "maybe_wireless": bool(WIRELESS_HINT.search(name)) and not denied,
                "suggest_name": sorted(entry["names"], key=len)[-1][:40] if entry["names"] else "",
                "suggest_kind": _guess_kind(name),
                "web_driver": web_drivers.match([k[0] for k in keys], name, denied) if links else None,
            })
        others.sort(key=lambda o: (not o["maybe_wireless"], o["denied"], o["name"].lower()))

        return {
            "devices": my_devices, "others": others, "settings": settings,
            "autostart": get_autostart(), "tray_running": _mutex_exists(TRAY_MUTEX), "version": _version(),
            "lang": language,
            "state_updated": read_state().get("updated"),
            "headsetcontrol": _headsetcontrol_path(),
            "engine": __import__("core.batteryhub", fromlist=["information"]).information(),
        }

    def save_settings(self, data):
        return save_settings(data)

    def update_settings(self, changes):
        """只改传进来的几项，其余以文件里的为准（v0.60）。
        以前页面把手上整份设置发回来保存；如果那份是切换语言之前拿到的，会把语言改回去。"""
        settings = load_settings()
        settings.update({k: v for k, v in dict(changes).items() if k in settings})
        return save_settings(settings)

    # ---------- 社区设备库 ----------
    def library_info(self):
        from core import library
        settings = load_settings()
        cur = library.current() or {}
        connected = {(f"{i['vendor_id']:04X}", f"{i['product_id']:04X}") for i in _enumerate()}
        enabled = set(settings["library_enabled"])
        devices = []
        for d in library.load_all():
            devices.append({
                "id": d.get("id"), "name": d.get("name"), "kind": d.get("kind", "mouse"),
                "vidpid": f"{d.get('vid', '')}:{d.get('pid', '')}", "author": d.get("author", ""),
                "notes": d.get("notes", ""), "ready": bool(d.get("ready")), "problem": d.get("problem"),
                "enabled": library.enabled_key(d) in enabled, "key": library.enabled_key(d),
                "present": (d.get("vid"), d.get("pid")) in connected,
            })
        return {"repo": settings["library_repo"], "ref": cur.get("ref"), "fetched": cur.get("fetched"),
                "devices": devices}

    def library_update(self):
        """下载设备库最新版本。返回 {ok, message, info}。"""
        from core import library
        settings = load_settings()
        repo = settings["library_repo"]
        try:
            ref = library.latest_ref(repo)
            cur = library.current() or {}
            if cur.get("ref") == ref and cur.get("repo") == repo:
                return {"ok": True, "message": tr("已经是最新版本", "Already up to date"), "info": self.library_info()}
            library.download(repo, ref)
        except Exception as e:
            return {"ok": False, "message": tr(f"更新失败：{e}", f"Update failed: {e}"), "info": self.library_info()}
        # 定义变了的设备，启用状态自动失效（key 里带着定义的校验值），这里顺手清理并触发托盘程序重新加载
        valid = {library.enabled_key(d) for d in library.load_all()}
        settings["library_enabled"] = [k for k in settings["library_enabled"] if k in valid]
        save_settings(settings)
        return {"ok": True, "message": tr(f"已更新到 {ref[:7]}", f"Updated to {ref[:7]}"), "info": self.library_info()}

    def library_enable(self, key, enabled):
        settings = load_settings()
        keys = set(settings["library_enabled"])
        keys.add(key) if enabled else keys.discard(key)
        settings["library_enabled"] = sorted(keys)
        save_settings(settings)
        return True

    # ---------- 快捷方式 ----------
    def make_shortcuts(self):
        """在桌面和开始菜单放"BatterySenti"快捷方式，指向这个程序（打开窗口）。"""
        set_language(load_settings()["language"])
        return make_shortcuts()

    def set_window_language(self, language):
        """切换语言后改窗口标题。"""
        import webview
        set_language(language)
        webview.windows[0].set_title(tr(*TITLE))
        return True

    # ---------- 托盘程序 ----------
    def open_web_driver(self, key):
        from core import web_drivers
        return web_drivers.open_driver(key)

    def open_wireshark_site(self):
        """适配引导第 1 步：用默认浏览器打开 Wireshark 官网下载页。网址写死，页面传不进别的地址。"""
        import webbrowser
        webbrowser.open("https://www.wireshark.org/download.html")
        return True

    def tray_running(self):
        return _mutex_exists(TRAY_MUTEX)

    def force_quit_tray(self):
        """退出命令 10 秒没反应时用：只结束托盘程序自己记下的那个进程（logs/tray.pid），
        而且先核对它确实是 Python 或 BatteryTray.exe，免得进程号被别的程序重用后误杀。"""
        from core.settings import read_pid
        pid = read_pid()
        if not pid or not _mutex_exists(TRAY_MUTEX) or sys.platform != "win32":
            return False
        flags = subprocess.CREATE_NO_WINDOW
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                           capture_output=True, creationflags=flags, timeout=10)
        name = r.stdout.decode("utf-8", "replace").split(",")[0].strip('"').lower()
        if name not in ("python.exe", "pythonw.exe", "batterysenti.exe", "batterytray.exe"):
            return False        # 进程号对不上托盘程序（可能已经退出、号被别的程序用了），不动它
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=flags, timeout=10)
        return True

    def tray_command(self, cmd):
        """立即刷新 / 退出托盘程序。托盘程序没在运行时什么都不做。"""
        if not _mutex_exists(TRAY_MUTEX):
            return False
        send_command(cmd)
        return True

    # ----- 从官方驱动学（core/capture_learn.py）：只读用户选的抓包文件，不和设备通信 -----
    def pick_capture(self):
        """弹出文件选择框，返回选中的抓包文件路径（没选返回空字符串）。"""
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = webview.windows[0].create_file_dialog(
            kind, allow_multiple=False, file_types=(tr("抓包文件", "Capture files") + " (*.pcapng;*.pcap)",
                                                    tr("所有文件", "All files") + " (*.*)"))
        if not picked:
            return ""
        return picked[0] if isinstance(picked, (list, tuple)) else str(picked)

    def learn_analyze(self, vidpid, files):
        """files：[{"path": ..., "pct": ...}]。分析结果留在内存里，保存时用。"""
        from core import capture_learn
        vid, pid = str(vidpid).split(":", 1)
        set_language(load_settings()["language"])
        captures = [(f["path"], f["pct"]) for f in files if f.get("path")]
        result = capture_learn.analyze(captures, vid, pid)
        self.__dict__.setdefault("learn_results", {})[vidpid] = result
        return {k: result.get(k) for k in ("ok", "savable", "confirmed", "message", "warnings", "others")}

    def learn_save(self, vidpid, name, kind):
        from core import capture_learn
        result = self.__dict__.get("learn_results", {}).get(vidpid)
        if not result or not result.get("ok"):
            raise ValueError(tr("先分析抓包", "Analyze the captures first"))
        iface = result["best"]["key"][2]
        cols = capture_learn.vendor_collections(result["vid"], result["pid"], iface if iface != "" else None)
        dev = capture_learn.save(result, name, kind if kind in ("mouse", "keyboard", "headset", "gamepad", "device")
                                 else "mouse", cols)
        send_command("refresh")
        return {"id": dev["id"] if dev["id"].startswith("learned:") else "learned:" + dev["id"], "name": dev["name"]}

    def learn_delete(self, dev_id):
        from core import capture_learn
        capture_learn.delete(dev_id)
        send_command("refresh")
        return True

    def save_ai_guide(self):
        """"让 AI 带你做"：先让用户选保存到哪个文件夹，再把 battery-adapt skill（ZIP）和单文件说明放进去，然后打开那个文件夹。
        只写文件，不和设备通信，不联网。用户取消选择时什么都不写。"""
        import shutil
        downloads = Path.home() / "Downloads"
        dest = self._pick_folder(downloads if downloads.is_dir() else Path.home())
        if not dest:
            return {"ok": False, "cancelled": True}
        dest = Path(dest)
        try:
            if FROZEN:
                dest.mkdir(parents=True, exist_ok=True)
                for f in (PROJECT_ROOT / "ai-guide").iterdir():
                    shutil.copy2(f, dest / f.name)
            else:
                from tools.pack_skill import write_guide
                write_guide(dest)
        except OSError as e:
            return {"ok": False, "message": str(e)}
        if sys.platform == "win32":
            os.startfile(str(dest))
        return {"ok": True, "path": str(dest)}

    def _pick_folder(self, start):
        """弹出选文件夹的窗口，从 start 开始。取消返回空字符串。"""
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        picked = webview.windows[0].create_file_dialog(kind, directory=str(start))
        if not picked:
            return ""
        return picked[0] if isinstance(picked, (list, tuple)) else str(picked)

    # ----- 手动估算电量（core/manual_battery.py） -----
    def manual_save(self, vidpid, name, kind, hours, pct):
        """新建或修改：读不到电量的设备，用户填续航（小时）和现在的电量。"""
        import time
        from core.manual_battery import clean as clean_manual
        vid, pid = str(vidpid).split(":", 1)
        entry = clean_manual({"new": {"name": name, "kind": kind, "vid": vid, "pid": pid, "hours": hours,
                                      "start_pct": pct, "reset_at": time.time()}})
        if not entry:    # 先检查再保存，填错了不会把原来的设置弄丢
            raise ValueError(tr("续航要在 0.5 到 5000 小时之间，电量在 1 到 100 之间",
                                "Battery life must be 0.5 to 5000 hours and the level 1 to 100"))
        settings = load_settings()
        settings["manual"].update(entry)
        saved = save_settings(settings)
        send_command("refresh")
        return saved

    def manual_charged(self, dev_id):
        """充满了：从 100% 重新开始算。"""
        import time
        settings = load_settings()
        cfg = settings["manual"].get(dev_id)
        if cfg:
            cfg.update(start_pct=100, reset_at=time.time())
            settings = save_settings(settings)
            send_command("refresh")
        return settings

    def manual_delete(self, dev_id):
        settings = load_settings()
        settings["manual"].pop(dev_id, None)
        settings = save_settings(settings)
        send_command("refresh")
        return settings

    def rename(self, dev_id, name):
        settings = load_settings()
        name = str(name).strip()[:40]
        if name:
            settings["names"][dev_id] = name
        else:
            settings["names"].pop(dev_id, None)   # 清空 = 恢复原名
        return save_settings(settings)

    def bar_previews(self):
        """显示页的样子预览（v1.02）：用托盘程序同一个函数画，和任务栏上看到的一模一样。
        返回 {样子: {"dark": PNG 的 data URL, "light": ...}}，按 2 倍画、页面上按一半大小显示。"""
        import base64
        import io
        from core.taskbar_widget import BAR_STYLES, render_strip
        low = load_settings()["low_battery_percent"]
        sample = [("mouse", 92, False, False, None), ("headset", 68, False, False, True), ("gamepad", min(15, low), False, True, None)]
        out = {}
        for style in BAR_STYLES:
            out[style] = {}
            for name, light in (("dark", False), ("light", True)):
                img = render_strip([item + (style,) for item in sample], 96, 2.0, light)
                buf = io.BytesIO()
                img.save(buf, "PNG")
                out[style][name] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return out

    def open_logs(self):
        folder = LOG_DIR
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            import os
            os.startfile(str(folder))
        return True

    def export_fingerprints(self):
        """Only cached HID descriptors; no vendor requests and no input capture."""
        from core.discovery import save_snapshot
        try:
            path = save_snapshot()
            return {"ok": True, "path": str(path)}
        except Exception as error:
            return {"ok": False, "message": str(error)}

    def diagnostics(self):
        """整理一份给别人看的诊断信息：只用已有的状态和日志，不和设备通信。
        复制到剪贴板，同时存到 logs/diagnostics.txt。"""
        from core.crash_report import copy_text
        text, path = self._save_diagnostics()
        return {"copied": copy_text(text), "path": str(path)}

    def _save_diagnostics(self):
        text = build_diagnostics(self.get_data())
        path = LOG_DIR / "diagnostics.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text, path

    def github_feedback(self):
        """去 GitHub 反馈（v1.04）：诊断信息复制到剪贴板，再用浏览器打开新建 issue 的网页，
        标题和正文预填好（正文最多 6000 字，末尾提醒 issue 是公开的）。只是打开网页，提交要用户自己点，不自动上传。"""
        from core import crash_report as cr
        text, path = self._save_diagnostics()
        copied = cr.copy_text(text)
        title = tr("反馈：", "Feedback: ") + f"BatterySenti {_version() or ''}".strip()
        opened = cr.open_url(cr.issue_url(title, text, copied, current_lang()))
        return {"copied": copied, "opened": opened, "path": str(path)}

    def set_autostart(self, enabled):
        return set_autostart(bool(enabled))

    def start_tray(self):
        if not _mutex_exists(TRAY_MUTEX):
            launch("tray")
        return True

    def clear_all_data(self):
        """清除所有数据（v0.68）：和 BatterySenti.exe --uninstall 一样，
        退出托盘、删开机自启、快捷方式、BatteryHub 忽略列表里我们写的条目、%LOCALAPPDATA%\\BatteryTray。
        另起一个进程去做，这个窗口马上关掉，免得窗口自己占着文件删不掉。"""
        import threading
        import webview
        launch("uninstall", ["--after-window"])
        threading.Timer(0.3, lambda: webview.windows[0].destroy()).start()
        return True


def tray_running():
    return _mutex_exists(TRAY_MUTEX)


def make_shortcuts():
    if sys.platform != "win32":
        return {"ok": False, "message": tr("只支持 Windows", "Windows only")}
    import base64
    from core.paths import launch_args
    args = launch_args("window")
    # 去掉最后的 --window：从快捷方式打开时顺便启动托盘。exe 不带参数，开发时是 pythonw app.py
    target, arguments = args[0], subprocess.list2cmdline(args[1:-1])
    icon = target if FROZEN else str(PROJECT_ROOT / "assets" / "app.ico")
    q = lambda s: "'" + str(s).replace("'", "''") + "'"   # PowerShell 单引号字符串
    name = DISPLAY_NAME
    script = "$s = New-Object -ComObject WScript.Shell\n"
    for folder in ("Desktop", "Programs"):
        for other in OLD_DISPLAY_NAMES:             # 旧版本的"外设电量" / "BatteryTray"快捷方式先删掉，免得有两个
            if other != name:
                script += f"Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('{folder}')) {q(other + '.lnk')}) -ErrorAction SilentlyContinue\n"
        script += (f"$p = Join-Path ([Environment]::GetFolderPath('{folder}')) {q(name + '.lnk')}\n"
                   f"$l = $s.CreateShortcut($p); $l.TargetPath = {q(target)}; $l.Arguments = {q(arguments)}\n"
                   f"$l.WorkingDirectory = {q(APP_DIR)}; $l.IconLocation = {q(icon)}; "
                   f"$l.Description = {q(name)}; $l.Save()\n")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                       capture_output=True, creationflags=0x08000000)
    if r.returncode != 0:
        return {"ok": False, "message": tr("创建失败：", "Couldn't create it: ") + r.stderr.decode("utf-8", "replace")[-200:]}
    return {"ok": True, "message": tr(f"已在桌面和开始菜单创建“{name}”", f"Created “{name}” on the desktop and Start menu")}


def _log_problems(limit=30):
    """battery.log 里最近的警告和错误（去掉重复）。"""
    lines = []
    for name in ("battery.log.1", "battery.log"):
        try:
            lines += (LOG_DIR / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            pass
    out, seen = [], set()
    for line in reversed(lines):
        if " WARNING " in line or " ERROR " in line:
            key = line.split(" ", 2)[-1]
            if key not in seen:
                seen.add(key)
                out.append(line)
        if len(out) >= limit:
            break
    return list(reversed(out))


def build_diagnostics(data):
    import platform
    try:
        from battery_tray import VERSION
    except Exception:
        VERSION = "?"
    try:
        import hid
        hid_text = f"正常（{len(hid.enumerate())} 个 HID 集合）"
    except Exception as e:
        hid_text = f"有问题：{e}"
    s = data["settings"]
    out = ["BatterySenti · 诊断信息",
           f"版本 {VERSION} · Python {platform.python_version()} · {platform.platform()}",
           f"hidapi：{hid_text}",
           f"托盘程序：{'运行中' if data['tray_running'] else '没有运行'} · 最近一次读取 {data['state_updated'] or '无'}",
           f"设置：蓝牙 {'开' if s['auto_bluetooth'] else '关'} · HID 标准 {'开' if s['auto_hid_standard'] else '关'}"
           f" · 品牌协议 {'开' if s['auto_families'] else '关'} · 芯片方案识别 {'开' if s['auto_chip'] else '关'}"
           f" · 间隔 {s['poll_seconds']} 秒",
           f"HeadsetControl：{data['headsetcontrol'] or '没有找到'}",
           f"BatteryHub：{data['engine']['status']} · 开关 {s.get('expanded_engine', True)}",
           "", "【已登记的设备与读取状态】"]
    for d in data["devices"]:
        pct = "--" if d["pct"] is None else f"{d['pct']}%"
        flags = [d["source"]] + (["芯片方案识别"] if d.get("chip") else []) \
            + (["已插入"] if d["present"] else ["未插入"]) + (["旧读数"] if d["stale"] else []) \
            + (["隐藏"] if d["hidden"] else [])
        out.append(f"  {d['orig_name']} [{d['vidpid'] or '-'}] {pct} ({', '.join(flags)})"
                   + (f" 问题：{d['problem']}" if d.get("problem") else "")
                   + (f" 状态：{d['note']['zh'] if isinstance(d['note'], dict) else d['note']}" if d.get("note") else "")
                   + (f" 驱动：{d['driver']}" if d.get("driver") else ""))
    if not data["devices"]:
        out.append("  （没有）")
    out += ["", "【已连接但尚未获得有效电量的设备】"]
    for o in data["others"]:
        out.append(f"  {o['name']} [{' / '.join(o.get('vidpids') or [o['vidpid']])}]" + (" 可能是无线" if o["maybe_wireless"] else "")
                   + (" 禁止列表" if o["denied"] else ""))
    if not data["others"]:
        out.append("  （没有）")
    problems = _log_problems()
    out += ["", "【日志里最近的警告和错误】"] + ([f"  {x}" for x in problems] or ["  （没有）"])
    return "\n".join(out) + "\n"


def _focus_existing():
    """设置窗口已经开着：把它切到前面，自己退出。
    窗口标题跟着语言变，中文、英文两个标题都找一遍。v1.04 以前把 TITLE 元组整个传给 FindWindowW，
    会报 ctypes.ArgumentError。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    u.FindWindowW.restype = wintypes.HWND
    u.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    u.SetForegroundWindow.argtypes = (wintypes.HWND,)
    for title in TITLE:
        hwnd = u.FindWindowW(None, title)
        if hwnd:
            u.ShowWindow(hwnd, 9)  # SW_RESTORE
            u.SetForegroundWindow(hwnd)
            return


def _dark_mode():
    """Windows 是不是深色模式（窗口打开前的底色跟着变，避免白屏一闪）。"""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def main():
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        main.lock = k.CreateMutexW(None, False, SETTINGS_MUTEX)
        if k.GetLastError() == 183:
            _focus_existing()
            return 0
    try:
        from core.settings import refresh_autostart
        refresh_autostart()
    except OSError:
        pass
    import webview
    _set_app_id()
    html = with_font((PROJECT_ROOT / "ui" / "settings.html").read_text(encoding="utf-8"))
    set_language(load_settings()["language"])
    webview.create_window(tr(*TITLE), html=html, js_api=Api(), width=980, height=700, min_size=(820, 560),
                          background_color="#17181b" if _dark_mode() else "#f4f5f7")
    icon = PROJECT_ROOT / "assets" / "app.ico"
    webview.start(_apply_window_icon, (icon,), icon=str(icon) if icon.is_file() else None)
    return 0


APP_USER_MODEL_ID = "BatterySenti.Settings"


def _set_app_id():
    """给设置窗口一个自己的程序标识（AppUserModelID）。从源码运行时进程是 pythonw.exe，
    不设的话任务栏把它算成 Python，显示 Python 图标、和别的 Python 程序归成一组（v0.64）。打包成 exe 后也无害。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _apply_window_icon(icon):
    """窗口出来后把标题栏和任务栏图标换成 assets/app.ico（v0.64）。
    pywebview 的 icon 参数在 Windows 上不起作用，窗口默认用进程 exe 的图标（源码运行时是 python.exe 的）。"""
    if sys.platform != "win32" or not icon.is_file():
        return
    import ctypes
    import time
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x0080
    sizes = ((0, user32.GetSystemMetrics(49)), (1, user32.GetSystemMetrics(11)))   # ICON_SMALL=SM_CXSMICON, ICON_BIG=SM_CXICON
    handles = {kind: user32.LoadImageW(None, str(icon), IMAGE_ICON, n, n, LR_LOADFROMFILE) for kind, n in sizes}
    pid = os.getpid()
    done = set()
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and hwnd not in done:
            for kind, handle in handles.items():
                if handle:
                    user32.SendMessageW(hwnd, WM_SETICON, kind, handle)
            done.add(hwnd)
        return True

    for _ in range(50):           # 窗口最多等 5 秒
        user32.EnumWindows(proto(each), 0)
        if done:
            break
        time.sleep(0.1)


if __name__ == "__main__":
    from core import crash_report
    crash_report.install()
    sys.exit(main())

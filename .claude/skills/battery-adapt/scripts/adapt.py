"""The only entry point of the battery-adapt skill: lets an AI guide a user to make BatterySenti read a device it can't read yet.

The AI works only through this script, and the script only calls code BatterySenti already has:
  capture parsing        core/capture_parse.py
  finding the command    core/capture_learn.analyze()
  saving and checking    core/capture_learn.save(), core/config.check_device()
  device library export  tools/make_library.py
There is no second "find the battery" implementation here. diagnose only explains why analyze found nothing;
its output can never be saved.

Hard rules (enforced in code, not only written in SKILL.md):
1. No subcommand accepts command bytes from the user or the AI. The only bytes ever sent are the ones analyze found
   in the capture, and config.check_device verifies them byte for byte against the evidence when saving.
2. Devices on the deny list are refused (analyze refuses them itself; every subcommand checks again).
3. Saving needs two captures at different levels that both match (capture_learn.save accepts savable results only).
4. Saving means BatterySenti starts sending this command on a schedule. So the first `save` only shows what will be
   sent plus a confirmation code; it saves only when run again with that code. The code is derived from the bytes,
   so it changes when they change. The script can't tell whether the user or the AI typed the code; the real gate is
   Claude Code's permission prompt (SKILL.md pre-approves no Python command, so every run asks the user).
5. Raw captures are never copied or uploaded. Evidence keeps only the frames that are used (capture_learn.save and
   make_library both do this). diagnose never prints interrupt data the device sends to the PC (that is where
   keystrokes are), only the frames it judged to be battery candidates.
6. After saving, a seal (adapt-seal.json, SHA-256 of the definition and evidence) is written. test-read and export
   check it first and refuse any definition edited by hand after saving (for example changed bytes).

Usage (on Windows, from the BatterySenti source folder):
  python .claude/skills/battery-adapt/scripts/adapt.py env
  python .claude/skills/battery-adapt/scripts/adapt.py hid-list
  python .claude/skills/battery-adapt/scripts/adapt.py capture-devices capture.pcapng
  python .claude/skills/battery-adapt/scripts/adapt.py analyze  --vidpid 3057:2002 a.pcapng=75 b.pcapng=90
  python .claude/skills/battery-adapt/scripts/adapt.py diagnose --vidpid 3057:2002 a.pcapng=75 b.pcapng=90
  python .claude/skills/battery-adapt/scripts/adapt.py save     --vidpid 3057:2002 --name "VAXEE NP-01S" --kind mouse a.pcapng=75 b.pcapng=90 [--confirm CODE]
  python .claude/skills/battery-adapt/scripts/adapt.py test-read --vidpid 3057:2002
  python .claude/skills/battery-adapt/scripts/adapt.py export   --vidpid 3057:2002 --library LIBRARY_FOLDER --author GITHUB_NAME [--id NEW_ID] [--notes TEXT]
Everything prints JSON for the AI, which then explains it to the user in the user's language.
BatterySenti's own analysis messages follow the Windows display language; set BATTERYSENTI_LANG=zh or en to choose.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _find_root():
    """BatterySenti source root: 4 levels above .claude/skills/battery-adapt/scripts in the repository;
    in the ZIP made for claude.ai, core/ sits in scripts/vendor/ (made by tools/pack_skill.py)."""
    env = os.environ.get("BATTERYSENTI_ROOT")
    cands = [Path(env)] if env else []
    if len(HERE.parents) > 3:
        cands.append(HERE.parents[3])
    cands.append(HERE / "vendor")
    for cand in cands:
        if (cand / "core" / "capture_learn.py").is_file():
            return cand
    raise SystemExit(json.dumps({"ok": False, "error": "BatterySenti source not found (core/capture_learn.py). "
                                 "Run this from the BatterySenti source folder, or set BATTERYSENTI_ROOT."}))


ROOT = _find_root()
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from core import capture_learn  # noqa: E402
from core.capture_parse import CaptureError, parse_file  # noqa: E402
from core.config import DENY_LIST, check_device, is_denied, norm_id  # noqa: E402,F401
from core.i18n import set_language  # noqa: E402

SEAL_NAME = "adapt-seal.json"
KINDS = ("mouse", "keyboard", "headset", "gamepad", "device")


# ---------------- helpers ----------------
def out(data, code=0):
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return code


def parse_vidpid(text):
    try:
        vid, pid = str(text).replace("-", ":").split(":")
        return norm_id(vid), norm_id(pid)
    except ValueError:
        raise SystemExit(out({"ok": False, "error": "Write VID:PID like 3057:2002"}, 2))


def parse_captures(items):
    caps = []
    for item in items:
        path, sep, pct = str(item).rpartition("=")
        if not sep or not path:
            raise SystemExit(out({"ok": False, "error": f"Write each capture as file=level, e.g. a.pcapng=75: {item}"}, 2))
        try:
            caps.append((path, int(pct)))
        except ValueError:
            raise SystemExit(out({"ok": False, "error": f"The level must be a whole number: {item}"}, 2))
    return caps


def refuse_denied(vid, pid):
    if is_denied(vid, pid):
        raise SystemExit(out({"ok": False, "refused": "deny_list",
                              "error": f"{vid}:{pid} is on the deny list ({DENY_LIST[(vid, pid)]}). "
                                       "BatterySenti never reads it, and this skill won't adapt it."}, 3))


def dev_id(vid, pid):
    return f"learned_{vid}_{pid}".lower()


def _req_summary(result):
    req_kind, rid, iface, req_hex, resp_kind, off, scale = result["best"]["key"]
    return {"request_method": req_kind, "report_id": rid, "interface": iface, "request_hex": req_hex,
            "request_bytes": len(req_hex) // 2, "response_method": resp_kind, "battery_offset": off,
            "battery_scale": scale,
            "evidence_frames": [{"capture": Path(result["captures"][h[3]]["path"]).name,
                                 "request_frame": h[0]["frame"], "response_frame": h[1]["frame"],
                                 "response_hex": h[1]["hex"], "battery_byte": h[2]}
                                for h in result["best"]["hits"][:6]]}


def disagreeing_replies(result):
    """analyze only looks at replies that match the level. Count replies to the same command (same prefix) whose
    battery byte holds some other value. BatterySenti may hit such a reply when polling (e.g. 0 right after the device
    wakes) and show a wrong level. This only warns; it never changes the result."""
    req_kind, rid, iface, req_hex, resp_kind, off, scale = result["best"]["key"]
    prefix = result["best"]["prefix"]
    good = {(h[3], h[2]) for h in result["best"]["hits"]}
    bad = []
    for ci, cap in enumerate(result["captures"]):
        for req, resp in cap["pairs"]:
            if req["hex"] != req_hex or not resp["hex"].startswith(prefix):
                continue
            data = bytes.fromhex(resp["hex"])
            if off < len(data) and (ci, data[off]) not in good:
                bad.append({"capture": cap["path"].name, "frame": resp["frame"], "value": data[off]})
    return bad


def confirm_code(vid, pid, name, kind, result):
    """Code = digest of what will be saved (device, bytes to send, how to read the reply). New content, new code."""
    s = _req_summary(result)
    key = json.dumps([vid, pid, name, kind, s["request_method"], s["report_id"], s["interface"], s["request_hex"],
                      s["response_method"], s["battery_offset"], s["battery_scale"]], ensure_ascii=False)
    return hashlib.sha256(key.encode()).hexdigest()[:8]


# ---------------- seal ----------------
def _learned_entry(raw_id):
    data = capture_learn._read_file()
    return next((d for d in data["devices"] if d.get("id") == raw_id), None)


def _seal_body(raw_id):
    entry = _learned_entry(raw_id)
    if entry is None:
        return None
    folder = capture_learn.LEARNED_DIR / "captures" / raw_id
    defn = {k: v for k, v in entry.items() if k != "learned"}
    return {"id": raw_id,
            "definition_sha256": hashlib.sha256(json.dumps(defn, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "evidence": {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                         for f in sorted(folder.glob("*.extracted.csv"))}}


def write_seal(raw_id):
    body = _seal_body(raw_id)
    (capture_learn.LEARNED_DIR / "captures" / raw_id / SEAL_NAME).write_text(
        json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")


def check_seal(raw_id):
    """None when the seal is intact; otherwise what is wrong."""
    path = capture_learn.LEARNED_DIR / "captures" / raw_id / SEAL_NAME
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "This definition wasn't saved with `adapt.py save` (no seal). Run save again with the original captures."
    if saved != _seal_body(raw_id):
        return ("The definition or its evidence changed after saving (seal mismatch). Run save again with the original "
                "captures; don't edit the files by hand.")
    return None


def load_learned(vid, pid):
    """Load the learned definition (checked byte for byte by check_device) and check its seal. Returns (dev, problem)."""
    raw_id = dev_id(vid, pid)
    dev = next((d for d in capture_learn.load_all() if d["id"] == "learned:" + raw_id), None)
    if dev is None:
        return None, f"No saved definition for {vid}:{pid} yet."
    if not dev["ready"]:
        return None, f"The definition failed its evidence check: {dev['problem']}"
    problem = check_seal(raw_id)
    return (None, problem) if problem else (dev, None)


# ---------------- subcommands ----------------
def cmd_env(args):
    info = {"ok": True, "platform": sys.platform, "python": sys.version.split()[0], "batterysenti_root": str(ROOT),
            "learned_dir": str(capture_learn.LEARNED_DIR)}
    try:
        import hid  # noqa: F401
        info["hidapi"] = True
    except ImportError:
        info["hidapi"] = False
    if sys.platform == "win32":
        pf = [Path(os.environ.get(k, "")) for k in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
        info["wireshark_installed"] = any((p / "Wireshark" / "Wireshark.exe").is_file() for p in pf)
        info["usbpcap_installed"] = any((p / "USBPcap" / "USBPcapCMD.exe").is_file() for p in pf)
        info["mode"] = "local"
    else:
        info["mode"] = "analysis-only"
        info["note"] = "Not Windows: you can only analyze uploaded captures; you can't test the device or save to BatterySenti."
    return out(info)


def _bus(path):
    p = path.decode(errors="ignore").upper() if isinstance(path, bytes) else str(path).upper()
    if "BTHLEDEVICE" in p or "00001812-0000-1000-8000-00805F9B34FB" in p:
        return "bluetooth-le"
    if "BTHENUM" in p or "00001124-0000-1000-8000-00805F9B34FB" in p:
        return "bluetooth"
    return "usb"


def cmd_hid_list(args):
    """Only lists the HID collections Windows knows about. Opens no device and sends nothing."""
    try:
        import hid
    except ImportError:
        return out({"ok": False, "error": "hidapi isn't installed: run pip install -r requirements.txt"}, 2)
    from core.config import load_devices
    try:
        builtin = {(d["vid"], d["pid"]) for d in load_devices()[1]}
    except Exception:
        builtin = set()
    learned = {(d["vid"], d["pid"]) for d in capture_learn.load_all()}
    seen = {}
    for i in hid.enumerate():
        vid, pid = f"{i['vendor_id']:04X}", f"{i['product_id']:04X}"
        d = seen.setdefault((vid, pid), {"vidpid": f"{vid}:{pid}", "product": i.get("product_string") or "",
                                         "manufacturer": i.get("manufacturer_string") or "",
                                         "connection": _bus(i.get("path", b"")), "collections": 0})
        d["collections"] += 1
        if (vid, pid) in DENY_LIST:
            d["status"] = "deny_list"
        elif (vid, pid) in builtin:
            d["status"] = "in_devices_json"
        elif (vid, pid) in learned:
            d["status"] = "learned"
    return out({"ok": True, "devices": sorted(seen.values(), key=lambda d: d["vidpid"]),
                "note": "Listed only; nothing was opened. BatterySenti's brand modules support many more devices: "
                        "whether the settings window shows a level is what counts."})


def cmd_capture_devices(args):
    """Which USB devices are in a capture (address, VID:PID, packet counts). Prints no data."""
    try:
        rows, desc = parse_file(args.capture)
    except (CaptureError, OSError) as e:
        return out({"ok": False, "error": str(e)}, 2)
    stats = {}
    for r in rows:
        s = stats.setdefault(r["device"], {"address": r["device"], "ids": sorted(desc.get(r["device"], [])),
                                           "out_commands": 0, "feature_replies": 0, "interrupt_in": 0})
        if r["dir"] == "OUT" and capture_learn._kind(r):
            s["out_commands"] += 1
        elif r["dir"] == "IN" and r["transfer"] == "CTRL" and r["request"] == "GET_REPORT":
            s["feature_replies"] += 1
        elif r["dir"] == "IN" and r["transfer"] == "INT":
            s["interrupt_in"] += 1
    res = {"ok": True, "devices": sorted(stats.values(), key=lambda s: s["address"])}
    if not desc:
        res["warning"] = ("No device descriptors in this capture: unplug and replug the receiver after starting the "
                          "capture, so the devices can be told apart.")
    return out(res)


def _analyze(args):
    vid, pid = parse_vidpid(args.vidpid)
    refuse_denied(vid, pid)
    return vid, pid, capture_learn.analyze(parse_captures(args.captures), vid, pid)


def cmd_analyze(args):
    vid, pid, r = _analyze(args)
    res = {k: r.get(k) for k in ("ok", "savable", "confirmed", "message", "warnings", "others")}
    if r.get("ok"):
        res["found"] = _req_summary(r)
        bad = disagreeing_replies(r)
        if bad:
            res["warnings"] = list(res.get("warnings") or []) + [
                f"{len(bad)} replies to the same command have another value in the battery byte (e.g. {bad[0]['value']}), "
                "maybe because the device had just woken up or needs an init command. After saving, BatterySenti may "
                "show 0% or a wrong level when it gets such a reply. Tell the user before saving."]
            res["disagreeing_replies"] = bad[:6]
        res["next"] = ("Savable: show the user the command in `found`, then run save." if r["savable"] else
                       "Not savable yet: needs two captures at different levels (ideally 10% or more apart).")
    else:
        res["next"] = "Run diagnose to see which case this is."
    return out(res, 0 if r.get("ok") else 1)


def cmd_diagnose(args):
    import diagnose
    vid, pid = parse_vidpid(args.vidpid)
    refuse_denied(vid, pid)
    return out(diagnose.diagnose(parse_captures(args.captures), vid, pid, bluetooth=args.bluetooth))


def cmd_save(args):
    if args.kind not in KINDS:
        return out({"ok": False, "error": f"--kind must be one of {', '.join(KINDS)}"}, 2)
    vid, pid, r = _analyze(args)
    if not r.get("ok"):
        return out({"ok": False, "error": r.get("message"), "next": "Run diagnose first."}, 1)
    if not r.get("savable"):
        return out({"ok": False, "refused": "need_two_levels",
                    "error": "Saving needs two captures at different levels that both match.",
                    "warnings": r.get("warnings")}, 3)
    name = args.name.strip()[:40]
    code = confirm_code(vid, pid, name, args.kind, r)
    summary = _req_summary(r)
    if args.confirm != code:
        return out({"ok": False, "needs_user_confirmation": True, "confirm_code": code,
                    "what_will_happen": (f"After saving, BatterySenti (if it is running) will send the command below to "
                                         f"{vid}:{pid} every few minutes. It is exactly what the official driver sent in "
                                         "the capture; not one byte was changed. Once the user agrees, run this again "
                                         f"with --confirm {code}."),
                    "device": f"{vid}:{pid}", "name": name, "kind": args.kind,
                    "request_method": summary["request_method"], "request_hex": summary["request_hex"],
                    "battery_offset": summary["battery_offset"], "battery_scale": summary["battery_scale"],
                    "disagreeing_replies": len(disagreeing_replies(r))}, 4)
    iface = r["best"]["key"][2]
    cols = capture_learn.vendor_collections(vid, pid, iface if iface != "" else None)
    try:
        dev = capture_learn.save(r, name, args.kind, cols)
    except capture_learn.ConfigError as e:
        return out({"ok": False, "error": str(e)}, 1)
    raw_id = dev_id(vid, pid)
    write_seal(raw_id)
    return out({"ok": True, "saved": raw_id, "ready": dev["ready"], "file": str(capture_learn.LEARNED_FILE),
                "next": "Run test-read once and compare with the official driver. The BatterySenti tray also picks "
                        "the definition up by itself."})


def cmd_test_read(args):
    vid, pid = parse_vidpid(args.vidpid)
    refuse_denied(vid, pid)
    dev, problem = load_learned(vid, pid)
    if dev is None:
        return out({"ok": False, "error": problem}, 3)
    from core.safe_hid import SafeReader
    try:
        pct, charging = SafeReader(dev).read_percent()
    except Exception as e:
        return out({"ok": False, "error": f"Read failed: {e}"}, 1)
    if pct is None:
        return out({"ok": False, "error": "No reply, or the reply didn't match. Check the receiver is plugged in and the "
                                          "device is awake, then try again."}, 1)
    return out({"ok": True, "percent": pct, "charging": charging,
                "next": "Compare with what the official driver shows now. Only submit to the library if they agree."})


def cmd_export(args):
    vid, pid = parse_vidpid(args.vidpid)
    refuse_denied(vid, pid)
    dev, problem = load_learned(vid, pid)
    if dev is None:
        return out({"ok": False, "error": problem}, 3)
    lib = Path(args.library).resolve()
    checker = lib / "tools" / "check_library.py"
    if not checker.is_file():
        return out({"ok": False, "error": f"{lib} isn't the device library repository (no tools/check_library.py). "
                                          "Clone the device library first."}, 2)
    from tools import make_library
    lib_id = args.id or dev_id(vid, pid)
    try:
        dev_file, evidence = make_library.export_learned(lib, dev_id(vid, pid), args.author, lib_id, args.notes)
        make_library.rebuild_index(lib)
    except SystemExit as e:
        return out({"ok": False, "step": "make_library", "error": str(e)}, 1)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    checked = subprocess.run([sys.executable, str(checker)], capture_output=True, text=True, encoding="utf-8",
                             cwd=lib, env=env)
    pcts = dev.get("learned", {}).get("pcts", [])
    body = PR_BODY.format(name=dev["name"], vidpid=f"{vid}:{pid}",
                          pcts=" / ".join(f"{p}%" for p in pcts) or "(fill in)")
    return out({"ok": checked.returncode == 0, "library_id": lib_id,
                "files": [str(Path(dev_file).relative_to(lib))] + [str(Path(e).relative_to(lib)) for e in evidence],
                "check_library": (checked.stdout + checked.stderr).strip()[-2000:],
                "pr_body_draft": body,
                "next": ("check_library passed. Fill in the '(fill in)' parts of pr_body_draft with the user, then open the PR."
                         if checked.returncode == 0 else "check_library failed; read its output.")},
               0 if checked.returncode == 0 else 1)


PR_BODY = """## 设备 / Device

- 型号 / Model: {name} (VID:PID {vidpid})
- 厂商软件和版本 / Vendor software & version: (fill in)
- 接收器或连接方式 / Receiver or connection: (fill in)

## 抓包时做了什么 / What you did while capturing

先开始抓包，再打开官方驱动，等电量显示出来后停止，没有改任何设置。定义由 BatterySenti 的 battery-adapt skill（core/capture_learn.analyze）从两次抓包里找出，命令字节是官方驱动原样发过的。
Started the capture, then opened the vendor software and waited for the battery level; changed no settings. The definition was found by BatterySenti's battery-adapt skill (core/capture_learn.analyze) from two captures; the command bytes are exactly what the vendor software sent.

## 厂商软件显示的电量 / Battery level shown by the vendor software

{pcts}

## 确认 / Checklist

- [x] 只包含读取命令，抓包时没有改任何设置 / Read commands only; no settings were changed while capturing
- [ ] 在我自己的电脑上，BatterySenti 用这个定义读到了正确的电量 / BatterySenti read the correct level with this definition on my PC
- [x] 本地运行 `python tools/check_library.py` 已通过 / `python tools/check_library.py` passes locally
- [x] 没有上传原始抓包 / No raw captures uploaded
- [ ] 同意按本仓库的许可证发布 / I agree to release this under the repository license
"""


def main(argv=None):
    set_language(os.environ.get("BATTERYSENTI_LANG", "auto"))
    p = argparse.ArgumentParser(description="BatterySenti device adaptation (battery-adapt skill)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("env")
    sub.add_parser("hid-list")
    s = sub.add_parser("capture-devices")
    s.add_argument("capture")
    for name in ("analyze", "diagnose", "save"):
        s = sub.add_parser(name)
        s.add_argument("--vidpid", required=True)
        s.add_argument("captures", nargs="+", help="file=level")
        if name == "diagnose":
            s.add_argument("--bluetooth", action="store_true", help="the device is connected over Bluetooth")
        if name == "save":
            s.add_argument("--name", required=True)
            s.add_argument("--kind", default="mouse")
            s.add_argument("--confirm", default="")
    s = sub.add_parser("test-read")
    s.add_argument("--vidpid", required=True)
    s = sub.add_parser("export")
    s.add_argument("--vidpid", required=True)
    s.add_argument("--library", required=True)
    s.add_argument("--author", required=True)
    s.add_argument("--id", default="")
    s.add_argument("--notes", default="")
    args = p.parse_args(argv)
    handler = {"env": cmd_env, "hid-list": cmd_hid_list, "capture-devices": cmd_capture_devices,
               "analyze": cmd_analyze, "diagnose": cmd_diagnose, "save": cmd_save,
               "test-read": cmd_test_read, "export": cmd_export}[args.cmd]
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())

"""When analyze finds no battery command, work out why. It only gives clues and next steps: its output can't be
saved and it never produces a command.

It reuses capture_learn's parsing and pairing (_target_devices, _pairs, _kind, _scale_values) and just relaxes
analyze's conditions to look for things that "almost match":
- wrong_capture        wrong interface / device not in the capture / receiver not replugged after starting
- level_unchanged      both captures at the same level, or too close
- no_commands          the driver sent the device no commands (driver opened before the capture, or the device pushes)
- push                 the level is in interrupt data the device sends by itself, with no command before it
- varying_command      every command the driver sends is different (sequence number or checksum): can't be replayed
- needs_init           replies to the same command sometimes carry the level and sometimes don't (init needed / asleep)
- unusual_scale        a byte follows the level but matches no known scale (percent, 0-255, 0-20, 0-10), or a voltage
- unpaired_reply       a battery reply exists but can't be paired with a command (too late, or mismatched types)
- bluetooth            the device is connected over Bluetooth, which USB captures can't see

Privacy: interrupt data the device sends to the PC (keystrokes live there) is never printed, only the frames judged
to be battery candidates.
"""

from pathlib import Path

from core import capture_learn as cl
from core.capture_parse import CaptureError, parse_file

MAX_SHOWN = 6


def _vals(scale, pct):
    return cl._scale_values(scale, pct)


def _matching_scale(values_by_pct):
    """Name of a scale under which every capture's value matches its level, or None."""
    for scale in cl.SCALE_ORDER:
        if all(v in _vals(scale, pct) for pct, v in values_by_pct):
            return scale
    return None


def _monotonic(values_by_pct):
    """Across captures at different levels, the values move in the same direction as the levels, and do change."""
    pts = sorted(values_by_pct)
    if len({p for p, _ in pts}) < 2 or len({v for _, v in pts}) < 2:
        return False
    diffs = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]) if b[0] != a[0]]
    return all(dv > 0 for _, dv in diffs) or all(dv < 0 for _, dv in diffs)


def _track(caps, items_of, width=1):
    """items_of(capture) gives [(group key, reply row)]. Group each capture by key and list the values seen at every
    position. width=1 looks at single bytes, width=2 at byte pairs (voltage; both endians). Returns candidates."""
    per = []
    for c in caps:
        groups = {}
        for key, r in items_of(c):
            groups.setdefault(key, []).append(r)
        found = {}
        for key, rows in groups.items():
            datas = [bytes.fromhex(r["hex"]) for r in rows]
            n = min(len(d) for d in datas)
            for off in range(1, n - width + 1):
                for endian in (("little", "big") if width == 2 else ("big",)):
                    vals = {int.from_bytes(d[off:off + width], endian) for d in datas}
                    found.setdefault((key, off, endian), (vals, rows))
        per.append(found)
    common = set(per[0])
    for f in per[1:]:
        common &= set(f)
    out = []
    for k in common:
        series = [(c["pct"], per[i][k][0]) for i, c in enumerate(caps)]
        consistent = all(len(v) == 1 for _, v in series)
        flat = [(p, next(iter(v))) for p, v in series if len(v) == 1]
        out.append({"key": k[0], "offset": k[1], "endian": k[2], "consistent": consistent,
                    "values": [sorted(v) for _, v in series], "flat": flat,
                    "rows": [per[i][k][1] for i in range(len(caps))]})
    return out


def _frames(cand, caps):
    shown = []
    for i, rows in enumerate(cand["rows"]):
        for r in rows[:2]:
            shown.append({"capture": caps[i]["name"], "frame": r["frame"], "dir": r["dir"], "transfer": r["transfer"],
                          "report_id": r["report_id"], "length": r["length"], "hex": r["hex"]})
    return shown[:MAX_SHOWN]


def _gap_to_command(caps, cand):
    """Seconds from the nearest earlier command to each candidate reply; None when there is none."""
    gaps = []
    for i, rows in enumerate(cand["rows"]):
        outs = [float(r["time"]) for r in caps[i]["rows"] if r["dir"] == "OUT" and cl._kind(r)]
        for r in rows:
            t = float(r["time"])
            before = [o for o in outs if o <= t]
            gaps.append(round(t - max(before), 3) if before else None)
    return gaps


def _sequence_or_checksum(hexes):
    datas = [bytes.fromhex(h) for h in hexes]
    n = min(len(d) for d in datas)
    varying = [i for i in range(n) if len({d[i] for d in datas}) > 1]
    kinds = []
    for pos in varying:
        seq = [d[pos] for d in datas]
        steps = [(b - a) % 256 for a, b in zip(seq, seq[1:])]
        if steps and sum(1 for s in steps if s == 1) >= 0.8 * len(steps):
            kinds.append({"type": "sequence", "byte": pos})
    if varying:
        last = max(varying)
        for start in (0, 1):
            for name, fn in (("sum", lambda b: sum(b) & 0xFF), ("xor", _xor), ("neg_sum", lambda b: (-sum(b)) & 0xFF)):
                if all(d[last] == fn(d[start:last]) for d in datas):
                    kinds.append({"type": "checksum", "byte": last, "rule": f"{name}(bytes {start}..{last - 1})"})
                    break
            else:
                continue
            break
    return varying, kinds


def _xor(b):
    x = 0
    for v in b:
        x ^= v
    return x


def _finding(code, detail, next_step, frames=None):
    f = {"code": code, "detail": detail, "next": next_step}
    if frames:
        f["frames"] = frames
    return f


NEXT = {
    "wrong_capture": "Capture again following references/capture.md: pick the USBPcap interface the receiver is on, unplug and replug the receiver after starting, then open the official driver.",
    "level_unchanged": "Capture again after the level shown by the official driver has changed by 10% or more (charging vs. not charging also counts if the number differs).",
    "no_commands": "Make sure the capture starts before the official driver opens (or switch to its battery page / refresh the web driver). If a new capture still has no commands, the device most likely pushes its level: treat it as push.",
    "push": "BatterySenti can only send one command and read the reply; it can't just listen for reports the device sends by itself yet. Open a BatterySenti issue with this diagnose output (never the raw capture) so support can be added.",
    "varying_command": "The driver's command carries a sequence number or checksum. By rule the AI may not change bytes to compute a new command, so this device can't be learned from captures. Open an issue with this diagnose output.",
    "needs_init": "The device may need a wake-up / init command first, or it was asleep. Move the mouse, refresh the level in the driver, and capture again; if it persists, open an issue (only single commands are supported now).",
    "unusual_scale": "A byte follows the level but doesn't match the numbers entered. Only numbers visible in the official driver may be used: if it shows bars or a range (e.g. 50-75%), try the upper and the lower bound once each; never guess other numbers to make it match. If it is a voltage, open an issue.",
    "unpaired_reply": "The battery reply can't be paired with a command (too late, or mismatched types). Open an issue with this diagnose output.",
    "bluetooth": "Over Bluetooth, USB captures can't see the device, so this method doesn't work. If it can use a receiver or a cable, connect it that way and capture. If it is Bluetooth-only, check whether Windows Settings > Bluetooth shows its level; if it does, BatterySenti reads that automatically.",
}


def diagnose(captures, vid, pid, bluetooth=False):
    result = cl.analyze(captures, vid, pid)
    res = {"ok": True, "analyze_ok": bool(result.get("ok")), "savable": bool(result.get("savable")),
           "analyze_message": result.get("message"), "findings": []}
    F = res["findings"]
    if bluetooth:
        F.append(_finding("bluetooth", "The user says the device is connected over Bluetooth.", NEXT["bluetooth"]))

    caps = []
    for path, pct in captures:
        try:
            rows, desc = parse_file(path)
        except (CaptureError, OSError) as e:
            F.append(_finding("wrong_capture", f"Can't read {Path(path).name}: {e}", NEXT["wrong_capture"]))
            return res
        devices, by_desc = cl._target_devices(rows, desc, vid, pid)
        caps.append({"name": Path(path).name, "pct": int(pct), "devices": set(devices),
                     "rows": [r for r in rows if r["device"] in devices], "by_desc": by_desc,
                     "ids": sorted({i for s in desc.values() for i in s})})

    for c in caps:
        if not c["by_desc"] and c["ids"]:
            F.append(_finding("wrong_capture", f"{c['name']} identifies {', '.join(c['ids'])} but not {vid}:{pid}. "
                              "Wrong USBPcap interface, or a wrong VID:PID.", NEXT["wrong_capture"]))
        elif not c["by_desc"]:
            F.append(_finding("wrong_capture", f"{c['name']} has no device descriptors, so {vid}:{pid} can't be identified (all devices were searched).",
                              NEXT["wrong_capture"]))
        if not c["rows"]:
            F.append(_finding("wrong_capture", f"{c['name']} has no data for this device.", NEXT["wrong_capture"]))
    pcts = [c["pct"] for c in caps]
    if len(set(pcts)) < 2:
        F.append(_finding("level_unchanged", "Only one level was captured, or both captures have the same level.", NEXT["level_unchanged"]))
    elif max(pcts) - min(pcts) < 10:
        F.append(_finding("level_unchanged", f"The levels are only {max(pcts) - min(pcts)}% apart: too close to tell real matches from coincidences.",
                          NEXT["level_unchanged"]))
    if result.get("savable"):
        res["summary"] = "analyze already found it and it is savable. If wrong_capture is listed, the device identified in the capture differs from the VID:PID entered: check that before saving."
        return res
    if not all(c["rows"] for c in caps):
        return res

    for c in caps:
        c["outs"] = [r for r in c["rows"] if r["dir"] == "OUT" and cl._kind(r)]
    if not any(c["outs"] for c in caps):
        F.append(_finding("no_commands", "In the capture the official driver sent this device no commands at all.", NEXT["no_commands"]))

    distinct = len(set(pcts)) >= 2

    def scale_ok(x):
        """One fixed value per capture at this position, matching each level under one scale (and changing between levels)."""
        if not x["consistent"]:
            return False
        if distinct:
            return bool(_matching_scale(x["flat"])) and len({v for _, v in x["flat"]}) > 1
        return any(x["flat"][0][1] in _vals(s, pcts[0]) for s in cl.SCALE_ORDER)

    for c in caps:
        c["pairs"] = cl._pairs(c["rows"], c["devices"])

    # 1. Sequence number / checksum: commands of one kind (type, length, report ID) differ every time,
    #    and the replies to that kind carry a byte that follows the level
    def group_of(req):
        return (cl._kind(req), req["length"], req["hex"][:2])

    by_group = _track(caps, lambda c: [(group_of(q), r) for q, r in c["pairs"]])
    battery_groups = {x["key"]: x for x in by_group if scale_ok(x)}
    for key, x in battery_groups.items():
        hexes = [q["hex"] for c in caps for q, _ in c["pairs"] if group_of(q) == key]
        uniq = list(dict.fromkeys(hexes))
        if len(uniq) < 3:
            continue
        varying, kinds = _sequence_or_checksum(hexes)
        if kinds:
            F.append(_finding("varying_command", f"The {key[0]} command ({key[1]} bytes, starting {key[2]}) was sent {len(hexes)} times "
                              f"with {len(uniq)} different contents; varying byte positions {varying}, judged as {kinds}. "
                              f"Byte {x['offset']} of the replies is {x['values']} per capture, matching the levels.",
                              NEXT["varying_command"], [{"hex": h} for h in uniq[:3]] + _frames(x, caps)[:2]))
    if any(f["code"] == "varying_command" for f in F):
        return _finish(res, caps)

    # 2. Every device reply (feature replies and interrupt reports), paired or not: find positions that follow the level
    def ins(c):
        return [((r["transfer"], r["report_id"], r["length"], r["hex"][:2]), r)
                for r in c["rows"] if r["dir"] == "IN" and cl._kind(r)]

    exact = [x for x in _track(caps, ins) if scale_ok(x)]
    for x in exact[:2]:
        gaps = _gap_to_command(caps, x)
        transfer = x["key"][0]
        if transfer == "INT" and all(g is None or g > 5 for g in gaps):
            code = "push"
        else:
            code = "unpaired_reply"
        F.append(_finding(code, f"Byte {x['offset']} of a {transfer} reply (length {x['key'][2]}) is {x['values']} per capture, "
                          f"matching the levels {pcts}; seconds since the previous command: {gaps[:4]}.",
                          NEXT[code], _frames(x, caps)))
    if exact:
        return _finish(res, caps)

    # 3. Replies to one command sometimes match and sometimes not: init needed / device asleep
    by_cmd = _track(caps, lambda c: [(q["hex"], r) for q, r in c["pairs"]])
    flaky = []
    for x in by_cmd:
        if not all(len(v) <= 3 for v in x["values"]):
            continue
        hits = [any(v in _vals(s, c["pct"]) for s in cl.SCALE_ORDER for v in vals) for c, vals in zip(caps, x["values"])]
        misses = [any(not any(v in _vals(s, c["pct"]) for s in cl.SCALE_ORDER) for v in vals)
                  for c, vals in zip(caps, x["values"])]
        if any(hits) and any(misses) and {v for vals in x["values"] for v in vals} & {0, 0xFF}:
            flaky.append(x)
    for x in flaky[:1]:
        F.append(_finding("needs_init", f"Byte {x['offset']} of replies to the same command took the values {x['values']} per capture; "
                          "some match the level, but not every time.", NEXT["needs_init"], _frames(x, caps)))
    if flaky or not distinct:
        return _finish(res, caps)

    # 4. Follows the level but no known scale (single byte), or looks like a voltage (two bytes, 2500-4500 mV)
    moving = [x for x in by_cmd if x["consistent"] and _monotonic(x["flat"])]
    # 0/1 flags (e.g. charging state) go last; bigger changes go first
    moving.sort(key=lambda x: ({v for _, v in x["flat"]} <= {0, 1}, -(max(v for _, v in x["flat"]) - min(v for _, v in x["flat"]))))
    if moving:
        desc = "; ".join(f"reply to command {x['key'][:12]}..., byte {x['offset']}: {x['values']}" for x in moving[:3])
        F.append(_finding("unusual_scale", f"{len(moving)} position(s) move in the same direction as the levels {pcts} but match no known scale. "
                          f"Most likely: {desc}.", NEXT["unusual_scale"], _frames(moving[0], caps)))
    else:
        volt = [x for x in _track(caps, lambda c: [(q["hex"], r) for q, r in c["pairs"]] + ins(c), width=2)
                if x["consistent"] and _monotonic(x["flat"]) and all(2500 <= v <= 4500 for _, v in x["flat"])]
        if volt:
            x = volt[0]
            F.append(_finding("unusual_scale", f"Reply bytes {x['offset']}-{x['offset'] + 1} ({x['endian']} endian) "
                              f"look like a battery voltage: {[v for _, v in x['flat']]} mV, following the level.", NEXT["unusual_scale"],
                              _frames(x, caps)))
    return _finish(res, caps)


def _finish(res, caps):
    F = res["findings"]
    if not F:
        F.append(_finding("unknown", "No known case fits. Maybe the driver never read the level during the capture, or the level is on another device address.",
                          NEXT["wrong_capture"] + " If that doesn't help, open an issue with this output."))
    # For people: commands the driver sent this device (PC-to-device data, no keystrokes), one of each
    cmds = []
    for c in caps:
        for r in c["outs"]:
            if r["hex"] not in [x["hex"] for x in cmds]:
                cmds.append({"capture": c["name"], "frame": r["frame"], "kind": cl._kind(r), "length": r["length"],
                             "hex": r["hex"][:64] + ("..." if len(r["hex"]) > 64 else "")})
    res["commands_seen"] = cmds[:15]
    res["commands_total"] = len(cmds)
    res["privacy"] = "Interrupt data sent by the device (may contain keystrokes) is not printed; only frames judged to be battery candidates are."
    return res

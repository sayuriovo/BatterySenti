---
name: battery-adapt
description: Guide a user, step by step, to make BatterySenti read the battery of a mouse, headset or keyboard it can't read yet: USB capture, analysis, saving, troubleshooting, library PR.
license: GPL-3.0 (the scripts call BatterySenti's GPL-3.0 code; full text in LICENSE at the repository root)
compatibility: Full flow needs Windows, Python 3 with hidapi, Wireshark with USBPcap, and the BatterySenti source folder. On claude.ai it can only analyze captures the user trimmed locally and uploaded.
metadata:
  project: BatterySenti
  repository: https://github.com/sayuriovo/BatterySenti
  author: sayuriovo
  version: "1.0"
allowed-tools: Read Glob Grep
---

# BatterySenti device adaptation guide

Goal: walk a **programming beginner** through teaching BatterySenti to read the battery level of their device.
The method: record the USB traffic between the official driver and the device (a "capture"), find the command the driver
uses to ask for the battery level and which byte of the reply holds it, save that as a definition BatterySenti can use,
and optionally share it in the community device library.

All analysis, saving and exporting goes through one script, `scripts/adapt.py` (written `adapt.py` below).
From the BatterySenti source folder the full form is:

```
python .claude/skills/battery-adapt/scripts/adapt.py SUBCOMMAND ...
```

It prints JSON. Read it, then explain it to the user in plain words **in the user's language** (if they write Chinese,
answer in Chinese; button names as they appear in their software).

## Hard rules (the script enforces them; you must follow them too)

1. **Never invent or change command bytes.** The only bytes ever sent to the device are the ones the official driver
   sent in the capture, found by `adapt.py analyze`. Don't hand-edit files in `%LOCALAPPDATA%\BatteryTray\learned\`,
   `protocol/devices.json` or any `.extracted.csv`; don't write your own script that talks to the device; never change
   bytes, compute a checksum or bump a sequence number "to make it work". Saved definitions are sealed, and a
   hand-edited one is refused.
2. **Devices on the deny list are refused.** Don't discuss ways around it.
3. **Saving needs two captures at different battery levels** (ideally 10% or more apart). With one capture you may only
   say "probably this one" and help the user capture again.
4. **The user must explicitly agree before saving.** After saving, BatterySenti sends the command on a schedule, so
   saving is "the first real command sent to the device". The first `adapt.py save` only returns
   `needs_user_confirmation` and a code. Explain `what_will_happen`, the command and the device name to the user,
   **wait until they clearly say yes in the chat**, then run it again with `--confirm CODE`. No answer means no second run.
5. **Privacy: never read, copy or upload a raw capture.** Captures can contain keystrokes, including passwords. Don't
   print capture contents with Read, cat, tshark, `tools/extract_reports.py` or anything else; use only `adapt.py`
   output, which shows just the frames that matter. Raw `.pcapng` files stay on the user's PC; don't ask them to send
   one anywhere.
6. **Be honest.** If something can't be done (e.g. the device pushes its level, or the command has a checksum), say so
   and say what the user can do next. Never force a result.

## Step 0: where are you running?

Run:

```
python .claude/skills/battery-adapt/scripts/adapt.py env
```

- It runs and `mode` is `local`: you are on the user's own Windows PC (Claude Code). Follow the **local flow** below.
- You can't run commands, or `mode` is `analysis-only` (claude.ai web or app, ChatGPT, other chat AIs): you can't reach
  the user's device. Follow the **web flow** in [references/web.md](references/web.md).
- "BatterySenti source not found": have the user open Claude Code in the BatterySenti source folder. Without the
  source, walk them through `git clone https://github.com/sayuriovo/BatterySenti.git`, `cd BatterySenti`,
  `pip install -r requirements.txt`.
- `hidapi` is false: have the user run `pip install -r requirements.txt`.

## Local flow (Claude Code on the user's Windows PC), 7 steps

Give one step at a time; wait for the user to finish and report back. Start each message with where they are, e.g.
"Step 2 of 7: first capture". Commands must be copy-pasteable.

1. **Check that adaptation is needed.** Ask for the model, the connection (USB receiver / cable / Bluetooth), the name
   of the official driver, and what BatterySenti's settings window shows for the device now. Find its VID:PID yourself
   with `adapt.py hid-list` (lists only; opens nothing, sends nothing), matching the product name; don't send the user
   to Device Manager.
   - `status` is `deny_list`: stop (rule 2).
   - `status` is `in_devices_json` or `learned`, or the settings window already shows a level: already supported.
     (If the user says they are only testing the skill with a supported device, you may continue, and at the end tell
     them to remove it with "Forget learned reading" in the settings window so it isn't listed twice.)
   - `connection` is `bluetooth` / `bluetooth-le`, or the device is Bluetooth-only: see "bluetooth" in
     [references/troubleshoot.md](references/troubleshoot.md).
   - Several candidates (one model can have a receiver ID and a cable ID): ask the user to unplug the receiver, run
     `hid-list` again, and see which entry disappeared.
2. **Capture twice.** Teach it step by step with [references/capture.md](references/capture.md). The two captures must
   be at different levels; write down the level the official driver shows each time.
3. **Check the captures.** Run `adapt.py capture-devices PATH` on each file. The VID:PID must be listed with
   `out_commands` above 0. Otherwise capture again following "Checking the captures" in capture.md.
4. **Analyze.** Run:
   ```
   python .claude/skills/battery-adapt/scripts/adapt.py analyze --vidpid VID:PID first.pcapng=LEVEL second.pcapng=LEVEL
   ```
   - `savable` is true: explain `found` (what command of how many bytes is sent, which reply byte is the level, which
     scale) and go to step 5. If there is a `disagreeing_replies` warning, tell the user the level may sometimes show
     0% or be wrong after saving.
   - `ok` is true but `savable` false: a second capture at a different level is missing; back to step 2.
   - `ok` is false: run `adapt.py diagnose` with the same arguments (add `--bluetooth` for Bluetooth devices) and
     explain the `code` of each finding with [references/troubleshoot.md](references/troubleshoot.md).
5. **Save (needs the user's yes).** Run `adapt.py save --vidpid VID:PID --name "MODEL" --kind mouse
   capture1=LEVEL capture2=LEVEL` (`--kind`: mouse / keyboard / headset / gamepad / device). After the user agrees
   (rule 4), run it again with `--confirm CODE`. The receiver must be plugged in (the script reads the device's HID
   collections from Windows).
6. **Verify.** Run `adapt.py test-read --vidpid VID:PID`. The level must agree with what the official driver shows right
   now (if the driver only shows bars, being inside that bar counts). If it doesn't, say so, have the user remove it
   with "Forget learned reading" in the settings window, and look at troubleshoot.md. If the BatterySenti tray is
   running it picks up the new definition by itself; ask the user to check the level in the tray.
7. **Share (optional).** If the user wants others to benefit, follow [references/library.md](references/library.md)
   to submit it to the community device library.

## Web flow (claude.ai, ChatGPT and other chat AIs)

See [references/web.md](references/web.md). In short: you can only analyze captures the user uploads **after trimming
them locally**. Always remind them to trim first, using the method in web.md. When something is found, the user saves it
on their own PC in BatterySenti's settings window ("No battery reading?" > "Learn from the official driver").

## Talking to a beginner

- Say what the step is for and roughly how long it takes, then give the actions. Name buttons exactly as the software
  shows them (Chinese or English UI).
- Use Windows paths. Put commands in code blocks, one at a time.
- When the user hits an error, ask them to copy the exact error text; don't guess.
- After each step, say how far along they are and how many steps are left.

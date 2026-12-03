# Web flow (claude.ai web or app, ChatGPT and other chat AIs)

Here you can't reach the user's PC or device: you can't list devices, send the device anything, or save to BatterySenti.
What you can do: teach the user to capture, analyze captures they upload (if you can run code, run `scripts/adapt.py` in
your sandbox), and troubleshoot. The final save is done by the user in BatterySenti's settings window, and all data stays
on their PC.

Tell the user this at the start, and mention that if they have Claude Code on their PC they can use this skill from the
BatterySenti source folder, which does everything locally with no uploads.

Use the same step numbering idea as the local flow: start each message with where they are, e.g. "Step 3 of 5: trimming".

## Step 1 of 5: check adaptation is needed, find the VID:PID

Ask for the model, the connection (receiver / cable / Bluetooth), the official driver's name, and what BatterySenti's
settings window shows for the device.
- The settings window already shows a level: no adaptation needed.
- Bluetooth only: see "bluetooth" in [troubleshoot.md](troubleshoot.md).

**VID:PID** (the device's ID; you need it to trim and analyze). Don't send the user hunting for it; get it the easy way:

- **From BatterySenti (default)**: in the settings window, next to the device click "No battery reading?" >
  "Learn from the official driver". The page shows "This device's VID:PID is XXXX:XXXX" under
  "Want an AI to walk you through it?". Ask the user to read it out to you.
- **Only if the device isn't listed there**, use PowerShell, which compares the devices before and after the receiver is
  plugged in. Open PowerShell (Start menu, type "PowerShell"), paste this **single line**, press Enter, and follow its
  prompts with the keyboard (Enter works even while the mouse receiver is unplugged):
  ```
  Read-Host 'Unplug the receiver, then press Enter'; $b = Get-PnpDevice -PresentOnly; Read-Host 'Plug it back in, wait 5 seconds, then press Enter'; Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -notin $b.InstanceId } | Format-List FriendlyName, InstanceId
  ```
  Each new entry's `InstanceId` contains `VID_xxxx&PID_xxxx`; those two 4-character codes are the VID:PID. Ask for only
  that part; the rest of the line may contain a serial number. If the receiver is the user's only mouse, warn them that
  the mouse stops while it is unplugged.

## Step 2 of 5: capture twice

Teach steps 1 to 4 of [capture.md](capture.md).

## Step 3 of 5: trim locally before uploading (required)

A raw capture can contain other devices on the same USB ports, including keystrokes. **Before uploading, trim it** so only
the target device is left. Wireshark can do this; nothing else to install:

1. Open the first capture in Wireshark.
2. In the "Apply a display filter" box at the top, type this (replace `0x3057` and `0x2002` with the device's VID and PID,
   keeping the `0x`) and press Enter:
   ```
   usb.idVendor == 0x3057 && usb.idProduct == 0x2002
   ```
   One or two rows remain. Their "Source" column reads something like `1.3.0`: the first number is the bus, the second the
   device address.
   - No rows: the receiver wasn't replugged during the capture; capture again following capture.md step 3.
   - Rows with different addresses (e.g. `1.3.0` and `1.7.0`): the receiver got a new address when replugged. Use the
     address from the **last** row, and check in step 4 that the trimmed file has only one device.
   Always match both VID and PID: a VID alone can belong to several devices of the same brand.
3. Replace the filter with this (put the two numbers from step 2 in place of `1` and `3`) and press Enter:
   ```
   usb.bus_id == 1 && usb.device_address == 3
   ```
   **If the target is a keyboard, or the receiver also serves a keyboard** (keyboard-and-mouse combo receivers), use this
   instead, which also drops the input reports where keystrokes live:
   ```
   usb.bus_id == 1 && usb.device_address == 3 && !(usb.transfer_type == 0x01 && usb.endpoint_address.direction == 1)
   ```
   (The cost: if the level happens to come in those reports, it can't be found. In that case, or whenever the user isn't
   sure the file is safe to share, switch to the local flow with Claude Code instead of uploading.)
4. File > Export Specified Packets, choose "All packets: Displayed", save as pcapng with `_trimmed` added to the name,
   e.g. `vaxee_85_trimmed.pcapng`.
5. Repeat for the second capture. **Its device address may differ**; look it up again as in step 2.
6. Upload only the two `_trimmed` files, together with the level the driver showed for each. Raw files stay on the PC.

## Step 4 of 5: analyze

If you can run code, run this in your sandbox (adjust the paths to where the uploads are):

```
python scripts/adapt.py capture-devices UPLOADED_FILE.pcapng
python scripts/adapt.py analyze --vidpid VID:PID first_trimmed.pcapng=LEVEL second_trimmed.pcapng=LEVEL
```

- `capture-devices` should list exactly one device address, with the right VID:PID. If other devices remain, the trimming
  didn't work: tell the user, and don't analyze the other devices' data.
- `analyze` finds it and `savable` is true: explain the result, then have the user save it on their PC: BatterySenti
  settings > "No battery reading?" next to the device > "Learn from the official driver" > "Start" > choose the two
  captures (raw or trimmed), enter the same levels > "Analyze" > "Save and test". The settings window runs the same
  analysis code (core/capture_learn.py), so the result is the same. Afterwards the tray reads the device on a schedule;
  ask the user to compare with the official driver.
- Nothing found: run `python scripts/adapt.py diagnose` with the same arguments and explain it with
  [troubleshoot.md](troubleshoot.md).

If you can't run code: tell the user you can't analyze files here and have them analyze in BatterySenti's settings
window ("Learn from the official driver"; nothing is uploaded). If it fails, ask them to copy the message it shows, and
use troubleshoot.md to work out the case with them.

## Step 5 of 5: verify

Ask the user whether the level BatterySenti shows agrees with the official driver. If it doesn't, have them remove it
with "Forget learned reading" in the settings window and look at troubleshoot.md together.

## What the web flow can't do

- Test the device, save definitions, or export to the device library. Submitting to the library needs Claude Code on
  the PC (or running the scripts by hand); see [library.md](library.md).
- Guarantee an upload was trimmed properly: that is why step 4 checks with `capture-devices` first.

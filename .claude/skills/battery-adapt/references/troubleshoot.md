# When no battery command is found: troubleshoot by diagnose code

When `adapt.py analyze` finds nothing, run `adapt.py diagnose` with the same arguments (add `--bluetooth` for Bluetooth
devices). It returns a `findings` list; each item has a `code` (which case), `detail` (the evidence), `next` (what to do)
and sometimes `frames` (the frames the evidence comes from). diagnose only gives clues: **its output can never be saved**
or used to hand-write a definition.

When explaining: say the conclusion (which case), then the evidence (numbers from `detail`), then the next step.
There may be several findings; handle the easiest first (wrong_capture, level_unchanged, no_commands).

Issues go to `https://github.com/sayuriovo/BatterySenti/issues/new`. Include: model, connection, official driver name and
version, the level the driver showed for each capture, and the full diagnose output. **Never attach raw captures.**
diagnose output contains no keyboard data and is safe to paste.

---

## wrong_capture: wrong interface, or the device can't be identified

Evidence: the VID:PIDs identified in the capture don't include the target; or the capture has no device descriptors;
or the target device has no data at all.

Next:
1. Confirm the VID:PID with `adapt.py hid-list` (unplug and replug the receiver; see which entry disappears and returns).
   Without command access, use the PowerShell method in [web.md](web.md) step 1.
2. Pick another USBPcap interface ([capture.md](capture.md) step 2) and replug the receiver after starting (step 3).
3. Check both captures with `adapt.py capture-devices` before analyzing.

## level_unchanged: the level didn't change, or barely

Evidence: both captures have the same level, or less than 10% apart.

Next: capture again once the number in the official driver has moved by 10% or more (use it for a while or charge it).
Always enter the number the driver showed **at the time**; never estimate.

## no_commands: the official driver sent no commands

Evidence: the device is in the capture, but the PC never sent it a read or write command.

Next:
1. Most often the driver was already open before the capture. Quit it completely (tray icon too), start capturing, then
   open it; refresh a web driver with F5.
2. Some drivers only ask for the level on a "battery" or "device info" page.
3. If a new capture still has no commands and diagnose also reports push, treat it as push.

## push: the device pushes its level by itself

Evidence: the level appears in interrupt data the device sends on its own, with no command from the PC in the seconds before.

Meaning: such devices report the level now and then without being asked. BatterySenti currently only does "send one
command, read one reply"; it can't just listen.

Next: tell the user honestly this can't be learned from captures yet, and suggest an issue (with the diagnose output) so
listening can be added. Meanwhile "Estimate from battery life" in the settings window works as a stopgap.

## varying_command: the command has a sequence number or checksum

Evidence: commands of the same kind differ every time; the changing byte looks like a counter that goes up by 1
(sequence) or equals the sum / XOR of the bytes before it (checksum); and the replies to these commands do carry the level.

Meaning: BatterySenti's rule is to replay only commands the driver actually sent, unchanged; it never changes bytes or
computes checksums. Replaying an old sequence number might be ignored or taken as something else, so it isn't done.

Next: tell the user this device can't be learned from captures, and suggest an issue (with the diagnose output).
"Estimate from battery life" works meanwhile. **Never** compute a new checksum or sequence number for the user, and never
suggest editing definition files.

## needs_init: needs an init command first, or the device was asleep

Evidence: the same command was sent several times, and the battery byte of the reply was sometimes 0 (or 255) and only
sometimes the level.

Next:
1. Before capturing, move the mouse (or put on the headset) so the device is awake; refresh the level in the driver once
   or twice; capture again.
2. If `analyze` then finds it but warns with `disagreeing_replies`, it can be saved, but tell the user the level may now
   and then show 0% or be wrong.
3. If it stays like this, the driver probably sends a wake-up / init command first. BatterySenti only supports single
   commands for now; suggest an issue.

## unusual_scale: a byte follows the level, but the scale doesn't match

Evidence: `detail` lists positions that move in the same direction as the levels and their values per capture, e.g.
`[[15], [18]]`; or two bytes that look like a battery voltage (mV).

Scales BatterySenti understands: plain percent, 0-255, 0-20 steps, 0-10 steps.

Next:
1. Ask the user: does the official driver show an exact number, or bars / a range?
   - **Bars or a range** (e.g. "50-75%"): analyze once with the upper bounds and once with the lower bounds.
     Example: when VAXEE's web driver shows "50-75%" and "80-100%", the bytes are 15 and 18, which on the 0-20 scale are
     75% and 90%; the upper bounds 75 / 90 find it.
   - **An exact number**: enter it exactly as shown; don't change it.
2. Only numbers visible in the official driver may be entered. **Never** try numbers the driver never showed to make it
   match, and never work a level backwards from a byte value. A result forced like that would show wrong levels later.
3. If it is a voltage, or the driver's numbers never match: suggest an issue (with the diagnose output).

## unpaired_reply: the battery reply was found but can't be paired with a command

Evidence: a reply carries a byte that follows the level, but it came more than 1 second after the previous command, or
the command and reply types aren't a pair BatterySenti knows (feature command with feature reply, output command with
input reply).

Next: suggest an issue (with the diagnose output); supporting this needs a program change.

## bluetooth: the device is connected over Bluetooth

Meaning: over Bluetooth the device's data doesn't travel over USB, so USBPcap can't record it and this method doesn't work.

Next:
1. If the device can also use a USB receiver or a cable, connect it that way and capture following [capture.md](capture.md).
2. Bluetooth only: open Windows Settings > Bluetooth & devices and check whether the device shows a battery level. If it
   does, BatterySenti reads it automatically (it reads that very value). If not, there is no way for now; "Estimate from
   battery life" can stand in.

## unknown: none of the above

Next: capture again carefully from the start following [capture.md](capture.md) (key points: start the capture before
opening the driver, replug the receiver, levels 10% or more apart). If that doesn't help, suggest an issue with the
diagnose output.

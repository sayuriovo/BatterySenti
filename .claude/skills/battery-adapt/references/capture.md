# Capture tutorial (for the AI: walk the user through it in this order, one step at a time)

## First, explain what a capture is and why two are needed

- **Capture**: Wireshark records the data going between the PC and a USB device. When the official driver shows the
  battery level, it first asks the device "how much battery?" and the device answers with a few bytes, one of which is
  the level. We look in the recording for that question and for which byte of the answer is the level.
- **Why two, at different levels**: in one capture, several bytes may happen to equal the level (a setting might also
  be 63). After the level changes, only the real battery byte changes with it. With a single capture BatterySenti could
  mistake a "write settings" command for a battery read, and replaying it later would undo settings the user changed
  since. That is why saving needs two.
- The two levels should be **10% or more apart**: e.g. once when full, again after a day or two of use; or while
  charging, if the driver then shows a different number.
- **Safety**: the capture only records what the official driver sends; BatterySenti will later replay exactly that one
  battery-read command. During a capture **don't change any setting, don't click firmware updates, and don't type**
  (keystrokes get recorded too).

## Step 1: install Wireshark and USBPcap (about 5 minutes, once)

1. In a browser open `https://www.wireshark.org/download.html` and download the **Windows x64 Installer**. Don't use
   third-party download sites.
2. Run it and click Next. On the components page (or the page asking whether to install **USBPcap**),
   **tick USBPcap**. It is off by default, and without it USB devices can't be captured. Keep the defaults for Npcap.
3. Restart if asked. USBPcap is a driver; its interfaces may not show up until a restart.
4. Open Wireshark. The interface list on the start page should show names like `USBPcap1`, `USBPcap2`.
   - None: restart the PC. Still none: close Wireshark, right-click its icon and choose "Run as administrator".
   - Still none: USBPcap probably wasn't ticked. Run the Wireshark installer again and tick it.

## Step 2: find which USBPcap interface the device is on

Each `USBPcapN` is one group of USB ports. We want the one **the receiver (or cable) is plugged into**.

- Easiest: on Wireshark's start page each `USBPcap` interface has a small activity line. Move the mouse (or talk into
  the headset) and see which one moves. If the target device is the mouse, that's it.
- Not a mouse (headset, keyboard): click the **gear icon** left of the USBPcap interface name. It lists the devices on
  that interface; if the device's name is there, that's the one.
- Still unsure: capture once on each USBPcap interface. `adapt.py capture-devices` will tell which capture contains the
  device.

**Protect privacy (strongly recommended)**: in the options behind the gear icon, if there is an option like
"Capture from all devices connected", untick it and tick only the target device (the receiver), so the keyboard isn't
recorded. Also tick "Capture from newly connected devices", otherwise the receiver is lost after you replug it in step 3.
If there is an option like "Inject already connected devices descriptors into capture data", tick it so the VID:PID can
be identified later. Option wording may differ slightly between versions.

## Step 3: first capture (about 2 minutes)

1. **Fully quit the official driver**, including its tray icon (right-click > Exit). For a web driver, close the page.
   Reason: the driver asks for the level only when it opens (or refreshes); if it is already open, the question is missed.
2. In Wireshark double-click the `USBPcapN` from step 2. Data starts scrolling.
3. **Unplug the receiver, wait 3 seconds, plug it back in** (or the cable). This puts the device's identity (VID:PID)
   into the capture. If you ticked "Inject ... descriptors" in step 2 you may skip this, but doing it does no harm.
   If the receiver belongs to your only mouse, the mouse stops for a few seconds; that's expected.
4. Open the official driver and go to the page that shows the battery. For a web driver, open the page and connect as it
   asks; if it is already open, press F5 once.
5. When the level appears, wait 10 more seconds. **Write down the number the driver shows** (e.g. 85).
   - If the driver shows only bars or a range (e.g. "50-75%"), write the range down exactly; tell the AI later.
6. Back in Wireshark, click the red square ■ (top left) to stop.
7. File > Save As, type **pcapng**, a name with model and level such as `vaxee_85.pcapng`, in an easy folder
   (e.g. `D:\captures\`).
8. Tell the AI the file path and the level.

## Step 4: second capture

When the level has changed by 10% or more (use the device for a while, or charge it a bit), repeat step 3 into another
file, e.g. `vaxee_62.pcapng`. Plugging in the charging cable until the driver shows a different number also works.

If the user wants a preview, the first file alone can be analyzed (`adapt.py analyze` with one file) and may show
"probably this one", but saving waits for the second capture.

## Step 5: checking the captures (the AI does this)

Run `adapt.py capture-devices PATH` on each file:

- The target VID:PID is listed and `out_commands` is above 0: ready to analyze.
- The target VID:PID is listed but `out_commands` is 0: the driver sent no commands. Usually it was already open before
  the capture, or its battery page wasn't opened. Capture again.
- The target VID:PID is missing and a `warning` says there are no descriptors: the receiver wasn't replugged. Capture
  again, replugging in step 3.
- The target VID:PID is missing and there is no warning: wrong USBPcap interface. Back to step 2.

## What to do with raw captures

- Raw `.pcapng` files stay on the user's PC. **Don't** send them to anyone, upload them to GitHub, chat apps or cloud drives.
- BatterySenti keeps only the frames it needs when saving and exporting. After adaptation and export are done, the raw
  captures can be deleted, or kept somewhere private for later troubleshooting.

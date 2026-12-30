# BatterySenti

**English** · [简体中文](README.zh-CN.md)

<img src="docs/images/taskbar.png" alt="Battery levels on the taskbar, with desktop cards" width="453"> <img src="docs/images/panel-en.png" alt="Battery panel opened from the tray icon" width="412">

<img src="docs/images/settings-en.png" alt="Settings window" width="760">

BatterySenti is a small Windows tray app that puts the battery level of your wireless mice, headsets, keyboards and controllers on the taskbar, so you don't have to open each vendor's software to check.

## Features

- **Taskbar battery bar**: shows each device's level right next to the tray area, with a bolt while charging.
- **Desktop cards** (off by default): one card per device in the bottom-right corner of the desktop, animated while charging. They sit on the desktop only and never cover your windows.
- **Battery panel** (new in v1.02): left-click the tray icon to open a panel with every device. If desktop cards are showing, they fly into the panel (you can turn the animation off). Click a device in the panel to add it to the taskbar battery bar or take it off; devices on the bar show as white cards. The bar has four looks to choose from in settings: icon + percent (default, same as v1.01), pill, ring and dial; green means fine, red means below your alert level.
- **Low-battery alerts**: a Windows notification when a device drops below your threshold.
- **Charging status**: shown when the device reports it; otherwise "possibly charging" is inferred from a rising level.
- **Settings window**: pages on the left (Devices, Reading, Display, General, Feedback, Library); the language follows Windows and one button switches between 中文 and English; rename or hide devices, or keep a device off the desktop cards only; set the read interval, alert level and start with Windows.
- **Picks up after a restart**: levels read in the last 30 minutes show up as soon as the app starts again.
- **Official web driver buttons** (off by default): for brands with an official web driver, a button next to the device opens it.

## Supported devices

The app reads battery levels in four ways and picks one automatically. Most devices have only been tested with simulated data; the ones verified on real hardware are listed below.

| Method | Coverage |
| --- | --- |
| Brand protocols | Logitech, Razer (mice, keyboards, headsets), SteelSeries, Glorious, VAXEE, ZOWIE, Pulsar / ATK / VXE / Kysona, G-Wolves, WLmouse, LAMZU, HyperX Haste 2, MCHOSE, Rapoo, Rongyuan receivers (Attack Shark and others), Sony controllers, Xbox wireless controllers |
| Chipset detection | Mice built on Compx chipsets, even when the brand has no dedicated support |
| Common standards | Bluetooth devices (the level Windows itself reads) and HID devices that declare a standard battery level |
| BatteryHub | The installer bundles the official, unmodified BatteryHub 1.1.0 by krisgfx9; devices it recognizes show up here too |

**Verified on real hardware:**

- VAXEE 8K receiver (level and charging status)
- ATK (Compx 8K receiver)
- Razer BlackShark V3 Pro
- Razer Viper V4 Pro
- Scyrox Turbo 8K (via chipset detection; matches the official driver)
- ZOWIE DW series (readable; the level is converted from voltage, and its accuracy is still being checked)

Xbox controllers show the real percentage from the Windows battery report when there is one (read through BatteryHub, v1.06). If only the coarse four-step level is available and the controller is plugged in, it is not shown, because that data is unreliable.

## Download and install

Get it from the [Releases](../../releases) page. No Python needed.

Download the installer `BatterySenti-Setup-<version>.exe` and double-click it; no admin rights needed. A desktop shortcut and start with Windows are optional. The app starts when setup finishes; after that, open it from the Start menu. Installing a newer version on top keeps your settings.

Requirements: 64-bit Windows 11. Not tested on Windows 10 yet.

**It may be blocked the first time.** The app isn't code-signed yet, so Windows may show "Windows protected your PC". Click "More info" → "Run anyway". Some antivirus software may flag it too. If you'd rather not, all the source code is in this repository and you can build it yourself; see [BUILD.md](BUILD.md).

## Using it

The app runs in the background. Devices whose receivers are plugged in show up on their own; there is nothing to set up.

- **Tray icon**: a mouse inside a ring; the ring shows the lowest battery level among your devices (green, or red below your alert level). Left-click opens the battery panel; right-click shows each device's level plus Settings and Quit. Windows 11 hides tray icons under the ^ by default; you can drag it out.
- **Settings window**: "My devices" are the ones being read; "Other connected devices" are connected but can't be read yet. The top-right corner has Refresh now and Quit; the language button sits next to the version at the bottom left.
- **Closing the settings window doesn't quit the app**; the taskbar levels keep showing. To quit, click "Quit" in the top-right corner of the settings window, or right-click the tray icon.
- **How often levels update**: every 5 minutes by default, adjustable in settings; every minute while charging. Some devices limit how often they can be asked, and the app slows down for those automatically.
- **When a device is asleep**: a sleeping mouse's receiver doesn't answer, so the last reading and its time are shown. Move the mouse and click "Refresh now".

## If a device can't be read

Find it under "Other connected devices" in the settings window and click "No battery reading?". There are two options. Above the device list there is also a step-by-step guide, "Battery not showing? You can add the device yourself" (new in v1.02), with three tabs: Estimate, Capture it yourself (5 steps; your progress is remembered) and Let an AI walk you through.

1. **Estimate from battery life** (1 minute): enter the device's battery life and the app counts down by usage time; click "Fully charged" after charging. The number is an estimate, and drain while the PC is off isn't counted.
2. **Learn from the official driver** (about 10 minutes, needs Wireshark): capture twice while the official driver shows the battery level (at two different levels), import the captures, and the app finds the command that reads the battery. Once learned, it reads the real level. (I'll be honest: I was too lazy to test this feature end to end. But my own devices were all added from Wireshark captures, so if something goes wrong, let me know.)
   Want an AI to walk you through it? On the same page, click "Save the AI guide" and drag the guide file into ChatGPT, Claude or another AI. In Claude Code, the BatterySenti source folder includes it as the `battery-adapt` skill (`.claude/skills/battery-adapt/`), which can also analyze the captures and help submit the result to the shared device library.

You can also:

- **Update the shared device library**: device definitions contributed by others live in [battery-device-library](https://github.com/sayuriovo/battery-device-library). Click "Check for updates" in settings; each newly downloaded definition stays off until you confirm it.
- **Send feedback**: click "Copy diagnostic info" at the bottom of the settings window and paste it into a GitHub Issue. The diagnostic info contains no device serial numbers.

## Privacy and safety

- **Read-only, never changes settings**: the app only sends battery-reading commands, plus the preparation commands the official software itself sends before reading. It never changes lighting, DPI, polling rate or any other setting.
- **Only talks to devices it recognizes**: commands go only to devices whose ID and interface both match. Devices it isn't sure about are listed but never contacted. A deny list keeps some devices off-limits entirely.
- **No keystroke logging**: the app never reads key input. When you import captures to learn from the official driver, only the few frames it needs are saved; the raw capture is not copied.
- **Network**: BatterySenti itself goes online only when you click "Check for updates" for the device library (it contacts GitHub). Web driver buttons open the official page in your browser. The bundled BatteryHub is used only through its command-line battery reading, which doesn't go online (its own update check runs only when you open BatteryHub by itself).
- **Where data lives**: settings and logs are in `%LOCALAPPDATA%\BatteryTray`, on your PC only. Nothing is uploaded.

## Uninstall

Uninstall BatterySenti in Windows Settings → Apps. Settings, logs, start with Windows and shortcuts are removed with it.

To clear the data without uninstalling: click "Clear all data" in the settings window (click twice to confirm).

## Credits and license

The device protocols draw on information gathered by many open-source projects. Thanks to their authors. The main ones:

- krisgfx9 / BatteryHub (GPL-3.0): the idea for the taskbar battery bar. The installer bundles its official, unmodified program, with its license and source code. Its original repository (github.com/krisgfx9/Wireless-Device-Battery-Monitor) has not been reachable since November 2026; the complete v1.1.0 source is in this repository's `batteryhub` folder.
- Protocol information from [OpenRazer](https://github.com/openrazer/openrazer), [Solaar](https://github.com/pwr-Solaar/Solaar), [HeadsetControl](https://github.com/Sapd/HeadsetControl) and other projects. Much of it was found through [HaloBattery](https://github.com/HeyOkay/HaloBattery) (MIT, a similar tray battery tool), which collects it.
- The settings window's style comes from my own [terrain-ui](https://github.com/sayuriovo/terrain-ui), whose look is inspired by the interface of *Arknights: Endfield*. This is an unofficial work and contains no game assets. The font is Saira (SIL OFL 1.1).

What each module drew on and where it came from is listed in full in [CREDITS.md](CREDITS.md).

BatterySenti is released under [GPL-3.0](LICENSE). Licenses for the third-party libraries bundled with the app are in the `_internal\licenses` folder inside the app folder.

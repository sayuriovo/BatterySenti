# Credits and sources

**English** · [简体中文](CREDITS.zh-CN.md)

BatterySenti builds on the open-source projects and documentation below. Thanks to their authors and contributors. Each project remains the property of its authors and is covered by its own license.

## Licenses

- **BatterySenti**: GPL-3.0; full text in [LICENSE](LICENSE).
- **Device definitions in the community library** ([sayuriovo/battery-device-library](https://github.com/sayuriovo/battery-device-library)): CC0 1.0.
- **Python libraries bundled in the installer** (pystray, pywebview, Pillow, hidapi, pythonnet and others): each one's license text is in the app folder's `_internal\licenses`, with a summary in `THIRD_PARTY_LICENSES.txt`, collected automatically at build time by `tools/collect_licenses.py`. pystray is LGPL-3.0: the source is public, so you can swap it out and rebuild. hidapi offers a choice of three licenses; BSD is used here.

## Bundled or called third-party components

| Component | Source / license | How it's used |
| --- | --- | --- |
| BatteryHub 1.1.0 (official release, unmodified) | krisgfx9/Wireless-Device-Battery-Monitor, GPL-3.0. The original repository has not been reachable since November 2026 | Run as a separate program through its `--json` command-line interface; the app reads the output. It was downloaded from the official release and checked against its SHA-256; since the original repository disappeared, this repository keeps the program itself in the batteryhub folder. The batteryhub folder also includes its license, third-party notices and the author's complete v1.1.0 tagged source (BatteryHub-1.1.0-source.zip, made with git archive from commit 7cc44f2, unmodified) |
| HeadsetControl (optional) | [Sapd/HeadsetControl](https://github.com/Sapd/HeadsetControl), GPL-3.0 | Installed by the user; not included or distributed here. `core/headsetcontrol.py` only calls its command-line interface and reads the JSON output |
| UI style, contour lines | [sayuriovo/terrain-ui](https://github.com/sayuriovo/terrain-ui), MIT (the author's own project; its look is inspired by the interface of *Arknights: Endfield*; unofficial, contains no game assets) | Colors and component rules of the settings window; its `assets/contours.js` for the page background; the desktop cards' contours are contours.js ported to Python (`core/contours.py`) |
| Saira font | [Omnibus-Type/Saira](https://github.com/Omnibus-Type/Saira), SIL Open Font License 1.1; file taken from the npm package @fontsource-variable/saira 5.3.0 | `assets/fonts/saira-latin.woff2` (settings window); license in `assets/fonts/OFL.txt` |
| Inno Setup 6 | [jrsoftware.org](https://jrsoftware.org/isinfo.php) | Builds the installer (build time only; not part of the app) |
| PyInstaller | [pyinstaller.org](https://pyinstaller.org/) | Packages the Python app as an exe (build time only) |

BatteryHub is GPL-3.0, and distributing its program means providing its source too, so the batteryhub folder in the installer must stay complete. This is our reading of the license, not legal advice.

## Ideas and approaches

| Source | What was borrowed | Where it's used |
| --- | --- | --- |
| krisgfx9/BatteryHub (GPL-3.0) | Embedding the levels left of the taskbar tray area; recognizing devices by vendor protocol family; generic HID battery levels; chipset detection (the 6 vendor VIDs of one chipset family, the exclusion list) | `core/taskbar_widget.py`, `core/hid_standard.py`, `core/pulsar_family.py`, the overall layered design |
| PowerShell examples from the Microsoft Q&A community, HyperNylium/Get-Bluetooth-Battery-Persentage, nikvoronin/WmiPnp, HaloBattery (MIT) | Bluetooth battery and connection-state property keys | `core/bluetooth.py` |
| Microsoft docs: XInputGetBatteryInformation | Battery type and four-step level of Xbox controllers and controller headsets | `core/xbox_xinput.py` |
| USB-IF *HID Usage Tables* | Battery Strength (page 0x06, usage 0x20) | `core/hid_standard.py` |
| [USBPcap capture format](https://desowin.org/usbpcap/captureformat.html), pcapng format draft | Reading .pcapng / .pcap files directly | `core/capture_parse.py` ("Learn from the official driver") |
| Vendors' official driver pages | Official web driver addresses, each noting where it was verified | `core/web_drivers.py` |
| s0ng1v/Octans (GPL-3.0) | Interaction ideas only: a panel that opens from the tray icon, choosing which devices show next to the tray, and offering several looks (including a ring and a tick dial). No code, name, logo or artwork was copied; the panel, icons and animations here are drawn from scratch in the terrain-ui style | `core/tray_panel.py`, `core/taskbar_widget.py` |
| Microsoft *Segoe Fluent Icons font* docs | Icon character codes (headset, mouse and others) | Taskbar battery bar, desktop cards |

## Protocol sources by module

Each module's header comment has more detailed references (specific files, PR and issue numbers). For some niche brands, BatteryHub is the only public source; for those, the protocol facts recorded in BatteryHub's driver comments and the original sources they cite were used. Much of this information was found through [HeyOkay/HaloBattery](https://github.com/HeyOkay/HaloBattery) (MIT), which collects it.

| Module | Devices | Sources |
| --- | --- | --- |
| `logitech_hidpp.py` | Devices on Logitech receivers | Receiver list from Solaar (GPL-2.0); message format from the Linux kernel's hid-logitech-hidpp.c (GPL-2.0). The voltage-to-level table is my own approximation |
| `logitech_centurion.py` | Logitech G PRO X 2 LIGHTSPEED headset | Solaar, HeadsetControl; via HaloBattery |
| `razer_mouse.py` | Razer wireless mice and keyboards | OpenRazer (GPL-2.0); model table cross-checked against xzeldon/razer-battery-report (MIT) |
| `razer_headsets.py` | Razer BlackShark and Barracuda headsets | OpenRazer PRs and issues, Modzeleczek/RazerNariBatteryLevel; via HaloBattery |
| `steelseries_mouse.py` | SteelSeries wireless mice | flozz/rivalcfg (WTFPL) |
| `glorious_mouse.py` | Glorious Model O / D Wireless | korkje/mxw (MIT) |
| `pulsar_family.py` | ATK / VXE / Pulsar / Kysona, Compx chipsets, Hitscan | Linux kernel hid-pulsar.c (GPL-2.0-or-later), libatk-rs (GPL-3.0), sopparus/hitscan-battery; the chipset-detection idea comes from BatteryHub |
| `pulsar_sonix.py` | Pulsar X2 V3 and other Sonix-based mice, Link 8K | darthsoup/PulsarBattery (MIT), bluesceada/pulsar-mouse-linux |
| `compx_split.py` | DAREU, iRocks, Endgame Gear XM2we, Redragon | vamyane/MousePower (MIT), okms/xm2we-linux (MIT), HaloBattery #309 |
| `feature83.py` | WLmouse, G-Wolves, LAMZU | G-Wolves web driver mouse.xyz, LAMZU web driver, Sheroune/lamzu-battery-monitory (MIT), WLmouse captures; via HaloBattery |
| `vaxee_mouse.py` | VAXEE wireless mice | VAXEE web driver, stuffz/mouse-battery-monitor, ryanlewis/mousebatt (MIT); matches my own captures |
| `zowie_mouse.py` | ZOWIE wireless mice | yleshchuk/zowie-battery (GPL-3.0, protocol facts only), IgnacioBarb/zowie-battery-tray (MIT) |
| `hyperx_haste.py` | HyperX Pulsefire Haste 2 Wireless | PMarinov1994/ngenuity-linux-cli; via HaloBattery |
| `alienware_kb.py` | Alienware Pro Wireless keyboard | Capture from HaloBattery #287 |
| `keychron_m5.py` | Keychron M5 (wired) | csutcliff/keychron-battery-dkms; via HaloBattery |
| `mchose_mouse.py` | MCHOSE mice | Jstdi001/MCHOSE-Monitor (MIT), alexfrih/mchose-linux, BatteryHub driver comments |
| `rongyuan.py` | Rongyuan receivers (Attack Shark, AJAZZ and others) | Receiver table from qu1ncky/BatteryTray (MIT) |
| `rapoo_mouse.py` | Rapoo VT series | Rapoo Hub, PyFlat/Device-Battery-Info, zbndev/rapoo_battery, qu1ncky/BatteryTray (MIT); via HaloBattery |
| `small_mice.py` | 18 niche brands / models | OpenMouse-Project/mouse-protocol; official web drivers or apps from Sprime, Ninjutso, EWEADN, DARKRIM and Press Play; syntactic-spice/coolermaster-usb-protocol, riVFerd/MM731-Controller, late-autumn-gif/mousedock (MIT), MoFeng2223/BrimDeck, tuttizpro218/t20-battery, B1Chat/BatteryWatch (MIT), DrStopor/ninjutso-battery-tray, BatteryHub driver comments |
| `sony_pad.py` | DualShock 4 / DualSense | Linux kernel hid-playstation.c (GPL-2.0) |

## Protocols from my own captures

The read commands for the Razer BlackShark V3 Pro, the VAXEE 8K receiver and ATK (Compx 8K receiver) come from USB captures of my own devices. They are in `protocol/devices.json`, with the evidence (only the frames used) in `captures/`.

## History

Versions v19–v22 included a reader component modified from BatteryHub's source (BatteryBridge.exe). v23 removed it in favor of calling the official, unmodified BatteryHub as described above.

# 致谢和来源

[English](CREDITS.md) · **简体中文**

BatterySenti 参考了下面这些开源项目和文档，感谢它们的作者和贡献者。各项目的版权归原作者所有，并适用各自的许可证。

## 许可证

- **BatterySenti**：GPL-3.0，全文见 [LICENSE](LICENSE)。
- **社区设备库**（[sayuriovo/battery-device-library](https://github.com/sayuriovo/battery-device-library)）里的设备定义：CC0 1.0。
- **安装包里打包的 Python 库**（pystray、pywebview、Pillow、hidapi、pythonnet 等）：各自的许可证原文在程序文件夹的 `_internal\licenses`，总表是 `THIRD_PARTY_LICENSES.txt`，打包时由 `tools/collect_licenses.py` 自动收集。pystray 是 LGPL-3.0：源码公开，可以换掉它自己重新打包。hidapi 三种许可证任选，这里选 BSD。

## 附带或调用的第三方组件

| 组件 | 来源 / 许可证 | 怎么用 |
| --- | --- | --- |
| BatteryHub 1.1.0（官方发布版，未修改） | krisgfx9/Wireless-Device-Battery-Monitor，GPL-3.0。原仓库从 2026 年 11 月起访问不到 | 作为独立程序运行它的命令行接口 `--json`，读结果。当初从官方 Release 下载并核对过 SHA-256；原仓库没了以后，程序本身也放在本仓库的 batteryhub 文件夹里。batteryhub 文件夹里还附带它的许可证、第三方声明，以及作者 v1.1.0 标签的完整源码（BatteryHub-1.1.0-source.zip，由 git archive 从提交 7cc44f2 生成，未修改） |
| HeadsetControl（可选） | [Sapd/HeadsetControl](https://github.com/Sapd/HeadsetControl)，GPL-3.0 | 用户自己安装，本项目不包含、不分发。`core/headsetcontrol.py` 只调用它的命令行接口、读 JSON 输出 |
| 界面风格、等高线 | [sayuriovo/terrain-ui](https://github.com/sayuriovo/terrain-ui)，MIT（本项目作者自己的项目；风格受《明日方舟：终末地》的界面启发，非官方，不含游戏素材） | 设置窗口的配色和组件规则；页面背景用它的 `assets/contours.js`；桌面卡片的等高线是把 contours.js 移植成 Python（`core/contours.py`） |
| Saira 字体 | [Omnibus-Type/Saira](https://github.com/Omnibus-Type/Saira)，SIL Open Font License 1.1；文件取自 npm 包 @fontsource-variable/saira 5.3.0 | `assets/fonts/saira-latin.woff2`（设置窗口用），许可证在 `assets/fonts/OFL.txt` |
| Inno Setup 6 | [jrsoftware.org](https://jrsoftware.org/isinfo.php) | 用来制作安装包（只在打包时用，不包含在程序里） |
| PyInstaller | [pyinstaller.org](https://pyinstaller.org/) | 把 Python 程序打包成 exe（只在打包时用） |

BatteryHub 是 GPL-3.0，分发它的程序要同时提供对应源码，所以安装包里的 batteryhub 文件夹要整个带上。这是我们对许可证的理解，不是法律意见。

## 思路和做法

| 来源 | 参考了什么 | 用在哪里 |
| --- | --- | --- |
| krisgfx9/BatteryHub（GPL-3.0） | 把电量嵌在任务栏托盘区左边；按厂商协议族识别设备；通用 HID 电量；按芯片方案识别（同一方案的 6 个厂商 VID、排除名单） | `core/taskbar_widget.py`、`core/hid_standard.py`、`core/pulsar_family.py`、整体分层设计 |
| Microsoft Q&A 社区的 PowerShell 示例、HyperNylium/Get-Bluetooth-Battery-Persentage、nikvoronin/WmiPnp、HaloBattery（MIT） | 蓝牙电量属性键和连接状态键 | `core/bluetooth.py` |
| Microsoft 文档 XInputGetBatteryInformation | Xbox 手柄和手柄耳机的电池类型、四档电量 | `core/xbox_xinput.py` |
| USB-IF《HID Usage Tables》 | Battery Strength（页 0x06、用途 0x20） | `core/hid_standard.py` |
| [USBPcap 抓包格式说明](https://desowin.org/usbpcap/captureformat.html)、pcapng 格式草案 | 自己读 .pcapng / .pcap 文件 | `core/capture_parse.py`（“从官方驱动学”） |
| 各厂商官网的驱动页 | 官方网页驱动地址，每条写了在哪里核实的 | `core/web_drivers.py` |
| s0ng1v/Octans（GPL-3.0） | 只参考了交互思路：从托盘图标弹出面板、选哪些设备显示在托盘旁边、有几种样子可选（包括电量环和刻度表）。没有用它的代码、名字、logo 和图片；这里的面板、图标和动画都是按 terrain-ui 风格自己画的 | `core/tray_panel.py`、`core/taskbar_widget.py` |
| Microsoft《Segoe Fluent Icons font》文档 | 图标字符编码（耳机、鼠标等） | 任务栏电量条、桌面卡片 |

## 各模块的协议资料

每个模块开头的注释里有更细的出处（具体文件、PR、issue 编号）。一些小众品牌除了 BatteryHub 以外找不到公开资料，这些用的是 BatteryHub 驱动注释里记录的协议事实和它引用的原始来源。很多资料是经 [HeyOkay/HaloBattery](https://github.com/HeyOkay/HaloBattery)（MIT）整理后找到的。

| 模块 | 设备 | 资料来源 |
| --- | --- | --- |
| `logitech_hidpp.py` | Logitech 接收器上的设备 | Solaar（GPL-2.0）的接收器列表；Linux 内核 hid-logitech-hidpp.c（GPL-2.0）的报文格式。电压换算电量的表是自己整理的近似值 |
| `logitech_centurion.py` | Logitech G PRO X 2 LIGHTSPEED 耳机 | Solaar、HeadsetControl；经 HaloBattery 整理 |
| `razer_mouse.py` | Razer 无线鼠标、键盘 | OpenRazer（GPL-2.0）；用 xzeldon/razer-battery-report（MIT）的型号表交叉核对 |
| `razer_headsets.py` | Razer BlackShark、Barracuda 耳机 | OpenRazer 的 PR 和 issue、Modzeleczek/RazerNariBatteryLevel；经 HaloBattery 整理 |
| `steelseries_mouse.py` | SteelSeries 无线鼠标 | flozz/rivalcfg（WTFPL） |
| `glorious_mouse.py` | Glorious Model O / D 无线 | korkje/mxw（MIT） |
| `pulsar_family.py` | ATK / VXE / Pulsar / Kysona、Compx 芯片方案、Hitscan | Linux 内核 hid-pulsar.c（GPL-2.0-or-later）、libatk-rs（GPL-3.0）、sopparus/hitscan-battery；芯片方案识别的思路来自 BatteryHub |
| `pulsar_sonix.py` | Pulsar X2 V3 等 Sonix 方案、Link 8K | darthsoup/PulsarBattery（MIT）、bluesceada/pulsar-mouse-linux |
| `compx_split.py` | DAREU、iRocks、Endgame Gear XM2we、Redragon | vamyane/MousePower（MIT）、okms/xm2we-linux（MIT）、HaloBattery #309 |
| `feature83.py` | WLmouse、G-Wolves、LAMZU | G-Wolves 网页驱动 mouse.xyz、LAMZU 网页驱动、Sheroune/lamzu-battery-monitory（MIT）、WLmouse 抓包；经 HaloBattery 整理 |
| `vaxee_mouse.py` | VAXEE 无线鼠标 | VAXEE 网页驱动、stuffz/mouse-battery-monitor、ryanlewis/mousebatt（MIT）；和自己的抓包一致 |
| `zowie_mouse.py` | ZOWIE 无线鼠标 | yleshchuk/zowie-battery（GPL-3.0，只借协议事实）、IgnacioBarb/zowie-battery-tray（MIT） |
| `hyperx_haste.py` | HyperX Pulsefire Haste 2 Wireless | PMarinov1994/ngenuity-linux-cli；经 HaloBattery 整理 |
| `alienware_kb.py` | Alienware Pro 无线键盘 | HaloBattery #287 的抓包 |
| `keychron_m5.py` | Keychron M5（插线） | csutcliff/keychron-battery-dkms；经 HaloBattery 整理 |
| `mchose_mouse.py` | MCHOSE 鼠标 | Jstdi001/MCHOSE-Monitor（MIT）、alexfrih/mchose-linux、BatteryHub 驱动注释 |
| `rongyuan.py` | 融远接收器（Attack Shark、AJAZZ 等） | qu1ncky/BatteryTray（MIT）的接收器表 |
| `rapoo_mouse.py` | 雷柏 VT 系列 | 雷柏 Rapoo Hub、PyFlat/Device-Battery-Info、zbndev/rapoo_battery、qu1ncky/BatteryTray（MIT）；经 HaloBattery 整理 |
| `small_mice.py` | 18 个小众品牌 / 型号 | OpenMouse-Project/mouse-protocol、Sprime / Ninjutso / EWEADN / DARKRIM / Press Play 的官方网页驱动或程序、syntactic-spice/coolermaster-usb-protocol、riVFerd/MM731-Controller、late-autumn-gif/mousedock（MIT）、MoFeng2223/BrimDeck、tuttizpro218/t20-battery、B1Chat/BatteryWatch（MIT）、DrStopor/ninjutso-battery-tray、BatteryHub 驱动注释 |
| `sony_pad.py` | DualShock 4 / DualSense | Linux 内核 hid-playstation.c（GPL-2.0） |

## 自己抓包得出的协议

Razer BlackShark V3 Pro、VAXEE 8K 接收器、ATK（Compx 8K 接收器）的读取报文来自对自己设备的 USB 抓包，写在 `protocol/devices.json`，证据（只留用到的几帧）在 `captures/`。

## 历史

v19–v22 曾经包含一个由 BatteryHub 源码修改而来的读取组件（BatteryBridge.exe）。v23 把它删掉了，改成上面说的“直接调用官方原版 BatteryHub”。

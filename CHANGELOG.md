# Changelog / 更新日志

**English** below · 中文在后面

## v1.06 (2026-12-30)

- Fixed some known issues.

## v1.05 (2026-12-30)

- Fixed some known issues.

## v1.04 (2026-12-07)

- Fixed some known issues.

## v1.03 (2026-12-04)

- Fixed some known issues.

## v1.02 (2026-12-03)

- **Battery panel**: left-click the tray icon to open a panel with every device. Desktop cards fly into the panel (the animation can be turned off). Click a device to add it to the taskbar battery bar or take it off; devices on the bar show as white cards.
- **Battery bar looks**: icon + percent (default, same as v1.01), pill, ring and dial. Green is fine, red is below your alert level.
- **Per-device display options**: a Show switch plus separate Taskbar and Desktop card options. A hidden device is still read and still gets low-battery alerts.
- **New settings window**: pages on the left (Devices, Reading, Display, General, Feedback, Library) and one button to switch between 中文 and English. The language follows Windows and falls back to English.
- **New tray icon and app logo**: a mouse inside a battery ring.
- **Add a device yourself**: a step-by-step guide above "Other connected devices" with three ways: estimate from battery life, capture it yourself with Wireshark (your progress is remembered), or let an AI walk you through it. "Save the AI guide" asks where to save the guide file and the `battery-adapt` skill ZIP.
- **battery-adapt skill** for Claude Code / claude.ai in `.claude/skills/battery-adapt/`.
- Fixed: the busy cursor kept spinning while the panel was open.
- Fixed: a thin see-through line at the bottom of the battery panel.
- Built-in device names show only brand + model in English, in both languages (for example "ZOWIE DW", "Razer Viper V3 Pro (wireless)").

## v1.01 (2026-11-27)

- Version numbers restart at 1.01 and go up by 0.01 each release.
- New tray icon and app icon (cut-corner battery).
- Credits for HaloBattery and the terrain-ui style (inspired by *Arknights: Endfield*) added to the README and CREDITS.
- Fixes carried over from v0.73: contour style on desktop cards, pinned dependency versions, SHA-256 check for the bundled BatteryHub.exe.

---

## v1.06（2026-12-30）

- 修复了一些已知问题。

## v1.05（2026-12-30）

- 修复了一些已知问题。

## v1.04（2026-12-07）

- 修复了一些已知问题。

## v1.03（2026-12-04）

- 修复了一些已知的问题。

## v1.02（2026-12-03）

- **电量面板**：左键点托盘图标弹出面板，列出所有设备。桌面卡片会飞进面板（动画可以关）。在面板里点设备，就能把它放进或拿出任务栏电量条，在电量条上的设备显示成白色卡片。
- **电量条样子**：图标 + 百分比（默认，和 v1.01 一样）、胶囊、数字环、刻度环。绿色是电量正常，红色是低于提醒线。
- **每台设备的显示选项**：一个“显示”总开关，加上“任务栏”“桌面卡片”两个小选项。关掉显示的设备照样读取，也照样有低电量提醒。
- **新设置窗口**：左侧导航（设备、读取、显示、通用、反馈、设备库），一个按钮切换中文和英文。语言跟随 Windows，读不到时用英文。
- **新托盘图标和程序图标**：鼠标加电量环。
- **自己适配设备**：“检测到的其他设备”上面加了分步引导，有三种办法：按续航估算、自己用 Wireshark 抓包适配（做到哪一步会记住）、让 AI 带你做。“保存 AI 向导”会先让你选保存位置，再放入说明文件和 `battery-adapt` skill 的 ZIP。
- 新增给 Claude Code / claude.ai 用的 **battery-adapt skill**，在 `.claude/skills/battery-adapt/`。
- 修复：打开面板时鼠标光标一直转圈。
- 修复：电量面板底部有一条透明的细缝，能看到桌面。
- 内置的设备名中英文界面都只显示英文的品牌 + 型号（比如“ZOWIE DW”“Razer Viper V3 Pro (wireless)”），不再带“系列”“（有线）”这类中文。

## v1.01（2026-11-27）

- 版本号从 1.01 开始，以后每次加 0.01。
- 托盘图标和程序图标换成切角电池。
- README 和 CREDITS 补上 HaloBattery 的致谢和 terrain-ui 风格说明（受《明日方舟：终末地》界面启发）。
- 带上 v0.73 的修复：桌面卡片等高线样式、依赖固定版本、附带的 BatteryHub.exe 加 SHA-256 校验。

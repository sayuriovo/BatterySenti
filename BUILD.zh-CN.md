# 从源码运行和打包

[English](BUILD.md) · **简体中文**

普通用户直接用安装包就行，见 [README](README.zh-CN.md)。这份写给想改代码或自己打包的人。

## 从源码运行

双击 `start.bat`。

- 电脑上没有合适的 Python（64 位 3.9–3.14）时，会问要不要自动安装（从 python.org 下载，只装给当前用户），按 Y。
- 会自动安装需要的组件（要联网，第一次一两分钟）。
- 然后弹出设置窗口，任务栏右下角出现电量。关掉窗口电量还在。

以后再双击 `start.bat`，或者在设置窗口里点“创建快捷方式”，从桌面的“BatterySenti”打开。

从 GitHub 下载的 zip，解压前先右键 →“属性”→ 勾选“解除锁定”，不然运行批处理时 Windows 会弹“无法验证发布者”。

## 排查

- **诊断信息**：设置窗口最下面“反馈问题”里点“复制诊断信息”。
- **`check.bat`**：在命令行里实际读一次电量，列出识别到的设备、每种识别方式找到几个、读不到的设备和报错。先退出托盘程序再运行。
- **日志**：设置窗口里点“打开日志文件夹”。

## 打包

- **`build_release.bat`**：做出发给别人的安装包 `dist\BatterySenti-Setup-<版本>.exe`。需要先装 Inno Setup 6（`winget install JRSoftware.InnoSetup`）。版本号取自 `battery_tray.py` 里的 `VERSION`。
- **`build_exe.bat`**：只做程序文件夹 `dist\BatterySenti`，不做安装包，自己试用时更快。

打包时会自动：

- 把 batteryhub 文件夹里的 BatteryHub（程序、许可证、源码包）一起放进程序文件夹。它的官方下载地址已经没了，所以 1.1.0 官方原版程序直接放在仓库里；
- 把抓包解析文件裁剪到只剩用到的几帧，原始抓包不打包；
- 收集第三方库的许可证到 `_internal\licenses`。

**发布新版本**：推送一个 v 开头的标签（例如 `v1.01`），GitHub Actions 会在 Windows 机器上自动打包，把安装包挂到 Releases 页面。

## 清除和数据位置

- 设置、日志和设备记录存在 `%LOCALAPPDATA%\BatteryTray`，不在源码文件夹里。从源码运行和安装版用的是同一个位置。
- 从源码运行时要清掉这些：双击 `uninstall.bat`（清除设置、日志、开机自启、快捷方式），或者在设置窗口里点“清除所有数据”，再删掉源码文件夹。
- 自己的抓包文件（`captures` 里的 `.pcapng`）可能录到键盘输入和其他设备的信息，不要提交到 GitHub。

# captures/ —— 抓包日志（协议来源记录）

这里保存你自己设备的抓包，作为协议来源的记录。
`protocol/devices.json` 引用某个抓包的帧号时，程序启动会核对那一帧的字节，对不上就不发。

## 文件夹和命名

```
captures/
  razer_blackshark_v3_pro/
    20261120_2130_synapse_85pct.pcapng      ← 原始抓包（不要改动、不要删）
    20261120_2130_synapse_85pct.notes.md    ← 你写的抓包记录（复制下面的模板）
    20261120_2130_synapse_85pct.extracted.csv  ← tools/extract_reports.py 自动生成
    20261120_2130_synapse_85pct.summary.txt    ← 同上
  vaxee_8k_receiver/
  compx_8k_dongle/
```

命名格式：`年月日_时分_用的官方软件_当时显示的电量pct.pcapng`

## 抓包记录模板（另存为 同名.notes.md）

```
设备：
接收器 VID:PID：
官方软件及版本：
抓包开始/结束时间：
官方软件显示的电量：      （开始时 __%，结束时 __%）
是否在充电：
抓包期间我做了什么：      例：只打开软件停在电量页面，2 分钟内没有点任何按钮
有没有点固件更新 / 改设置：没有
USBPcap 里勾选了哪些设备：
Wireshark 里该设备的地址：  例：1.5（用 --list-devices 查）
```

## 安全和隐私

- 抓包期间不点固件更新，不改任何设置（灯效、DPI、回报率、EQ 都不要动）。
- 抓包期间不要打字。USB 抓包能记录键盘按键，如果键盘和接收器在同一个 USBPcap 接口上，密码也可能被录进去。
  在 Wireshark 的 USBPcap 选项里只勾选目标接收器，可以避免这个问题。
- 抓包文件里有设备序列号等信息。公开到 GitHub 时，原始 .pcapng、.summary.txt 和完整的 .extracted.csv 都不要上传；
  仓库里只放 tools/build_release.py 裁剪过的 .extracted.csv（只剩 devices.json 引用的几帧），程序启动时要用它核对字节。

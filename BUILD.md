# Running from source and building

**English** · [简体中文](BUILD.zh-CN.md)

Regular users can just use the installer; see the [README](README.md). This is for anyone who wants to change the code or build it themselves.

## Running from source

Double-click `start.bat`.

- If there is no suitable Python (64-bit 3.9–3.14), it asks whether to install one automatically (downloaded from python.org, installed for the current user only). Press Y.
- It installs the required packages (needs internet; a minute or two the first time).
- The settings window then opens and the battery levels appear on the taskbar. Closing the window keeps the levels there.

After that, double-click `start.bat` again, or click "Create" next to Shortcut in the settings window and open "BatterySenti" from the desktop.

For a zip downloaded from GitHub, right-click it → Properties → tick "Unblock" before unzipping; otherwise Windows shows "publisher could not be verified" when you run the batch files.

## Troubleshooting

- **Diagnostic info**: click "Copy diagnostic info" under "Report a problem" at the bottom of the settings window.
- **`check.bat`**: reads the battery once in a console window and lists the devices found, how many each method found, the devices it can't read and any errors. Quit the tray app before running it.
- **Logs**: click "Open log folder" in the settings window.

## Building

- **`build_release.bat`**: makes the installer to give to others, `dist\BatterySenti-Setup-<version>.exe`. Needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`). The version comes from `VERSION` in `battery_tray.py`.
- **`build_exe.bat`**: makes only the app folder `dist\BatterySenti`, without the installer; quicker for trying things out.

Building automatically:

- copies BatteryHub from the batteryhub folder (program, license and source package) into the app folder. Its original download page is gone, so the official 1.1.0 program is kept in this repository;
- trims the capture files down to the few frames that are used; raw captures are not bundled;
- collects the third-party library licenses into `_internal\licenses`.

**Releasing a new version**: push a tag starting with v (for example `v1.01`). GitHub Actions builds the installer on a Windows machine and attaches it to the Releases page.

## Clearing data and where it lives

- Settings, logs and device history are in `%LOCALAPPDATA%\BatteryTray`, not in the source folder. Running from source and the installed version use the same location.
- To clear them when running from source: double-click `uninstall.bat` (clears settings, logs, start with Windows and shortcuts), or click "Clear all data" in the settings window, then delete the source folder.
- Your own capture files (the `.pcapng` files in `captures`) may contain keystrokes and data from other devices. Don't commit them to GitHub.

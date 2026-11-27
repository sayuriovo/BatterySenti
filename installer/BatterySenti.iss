; BatterySenti 安装包（Inno Setup 6）。不要直接编译，运行 build_release.bat 或 GitHub Actions，
; 它们会先用 PyInstaller 打出 dist\BatterySenti，再把版本号传进来：iscc /DAppVersion=0.64 installer\BatterySenti.iss
;
; - 装给当前用户（%LOCALAPPDATA%\Programs\BatterySenti），不需要管理员权限，不弹 UAC。
; - 开始菜单快捷方式；桌面快捷方式和开机自启是可选项。
; - 开机自启交给程序自己登记（BatterySenti.exe --autostart on），和设置窗口里的开关是同一个，不会两边对不上。
; - 卸载时先运行 BatterySenti.exe --uninstall --quiet：退出托盘、删开机自启、清理 BatteryHub 忽略列表里我们写的条目、
;   删设置和日志（%LOCALAPPDATA%\BatteryTray），再由卸载程序删程序文件夹。

#ifndef AppVersion
  #define AppVersion "0.0"
#endif
#define AppName "BatterySenti"
#define AppExe "BatterySenti.exe"

[Setup]
; AppId 固定不变，以后的版本装上去才会覆盖旧版本、共用一个卸载项
AppId={{6F3C2A51-8B7E-4D2B-9C61-0B5A7E3D9F14}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=sayuriovo
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; 覆盖安装时自动关掉正在运行的 BatterySenti（托盘和设置窗口）
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif

[CustomMessages]
en.AutoStart=Start BatterySenti when I sign in to Windows
en.Extra=Extra options:
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
zh.AutoStart=登录 Windows 后自动启动 BatterySenti
zh.Extra=其他选项：
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:AutoStart}"; GroupDescription: "{cm:Extra}"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--autostart on"; Flags: runhidden waituntilterminated; Tasks: autostart
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#AppExe}"; Parameters: "--uninstall --quiet"; Flags: runhidden waituntilterminated; RunOnceId: "BatterySentiCleanup"

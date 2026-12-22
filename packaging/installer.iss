; Установщик для Windows (Inno Setup 6). Версия передаётся из сборки: ISCC /DAppVersion=1.2.3
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C5B0E4E-7A1F-4C1B-9F3D-2B8E1A9C4D21}
AppName=iFlasher
AppVersion={#AppVersion}
AppPublisher=iFlasher
DefaultDirName={autopf}\iFlasher
DefaultGroupName=iFlasher
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=iFlasher-Setup-Windows
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
SetupIconFile=..\iflasher\assets\icon.ico
UninstallDisplayIcon={app}\iFlasher.exe
; Для самообновления: тихо закрываем запущенную программу, чтобы заменить файлы.
CloseApplications=force
RestartApplications=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\iFlasher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\iFlasher"; Filename: "{app}\iFlasher.exe"
Name: "{autodesktop}\iFlasher"; Filename: "{app}\iFlasher.exe"; Tasks: desktopicon

[Run]
; Обычная установка — галочка «Запустить iFlasher».
Filename: "{app}\iFlasher.exe"; Description: "{cm:LaunchProgram,iFlasher}"; Flags: nowait postinstall skipifsilent
; Тихое самообновление — запускаем программу автоматически после замены файлов.
Filename: "{app}\iFlasher.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

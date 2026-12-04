; Per-user Setup.exe for Analytics (Inno Setup 6; issue #632, ADR 0011).
; Packs the same dist\Analytics bundle as the publication ZIP:
;
;   ISCC.exe /DAppVersion=<version> desktop\installer.iss
;
; The installed app updates itself in place: desktop/updater.py and
; update_helper.ps1 swap Analytics.exe and _internal in this folder, which
; is user-writable. User data (%USERPROFILE%\Documents\analytics_data) and updater
; state (%LOCALAPPDATA%\Analytics) are never installed or removed here.
; Contract: docs/build-release.md, "Installer".

#ifndef AppVersion
  #error Pass the publication version: ISCC.exe /DAppVersion=<version> desktop\installer.iss
#endif

[Setup]
; Fixed AppId: a newer Setup.exe installs over the existing install.
AppId={{444CE8B1-A186-43DF-9B0D-4BE59C85D541}
AppName=Analytics
AppVersion={#AppVersion}
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Analytics
DisableDirPage=yes
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\Analytics.exe
SetupIconFile=..\docs\brand\assets\analytics.ico
OutputDir=..\dist
OutputBaseFilename=Analytics-Setup-v{#AppVersion}
; CloseApplications keeps its default (yes): a running app is detected and the
; user is asked to close it before files are replaced.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
Type: files; Name: "{app}\CVMAnalytics.exe"
Type: files; Name: "{autoprograms}\CVM Analytics.lnk"
Type: files; Name: "{autodesktop}\CVM Analytics.lnk"
; Same as update_helper.ps1: replace _internal whole so no stale files remain.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Analytics\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Analytics"; Filename: "{app}\Analytics.exe"
Name: "{autodesktop}\Analytics"; Filename: "{app}\Analytics.exe"; Tasks: desktopicon

[UninstallDelete]
; In-app updates replace these two bundle entries with files this uninstaller
; did not log. Only bundle entries are listed; {app} itself is removed only
; when it is empty.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\Analytics.exe"

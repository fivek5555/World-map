Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"
!define APP "WorldForge"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorldForge"
Name "WorldForge v1.1.0"
OutFile "${OUT}\WorldForge-v1.1.0-Windows-x64-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\WorldForge"
InstallDirRegKey HKCU "${UNKEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor zlib
SetCompress auto
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "1.1.0.0"
VIAddVersionKey "ProductName" "WorldForge"
VIAddVersionKey "CompanyName" "Anno"
VIAddVersionKey "ProductVersion" "1.1.0"
VIAddVersionKey "FileVersion" "1.1.0"
VIAddVersionKey "FileDescription" "WorldForge v1.1.0 安装程序"
VIAddVersionKey "LegalCopyright" "Anno"
!define MUI_ICON "..\assets\WorldForge.ico"
!define MUI_UNICON "..\assets\WorldForge.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "欢迎安装 WorldForge v1.1.0"
!define MUI_WELCOMEPAGE_TEXT "为当前用户安装架空历史地图创作工具，包含离线世界底图及自然地理数据。$\r$\n$\r$\n请先保存作品并退出正在运行的 WorldForge。请选择独立的应用目录，项目和图片请保存在文档目录。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\WorldForge.exe"
!define MUI_FINISHPAGE_RUN_TEXT "启动 WorldForge"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "请在 64 位 Windows 上安装 WorldForge。"
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext current
FunctionEnd

Section "WorldForge v1.1.0 和离线地图（必选）" Core
  SectionIn RO
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  StrCmp $0 "" fresh
  StrCmp $0 "$INSTDIR" install
  MessageBox MB_ICONSTOP "已在其他目录安装。请先卸载旧程序再更换目录。" /SD IDOK
  Abort
fresh:
  IfFileExists "$INSTDIR\*.*" 0 install
  MessageBox MB_ICONSTOP "请选择空目录，避免覆盖已有文件。" /SD IDOK
  Abort
install:
  SetOutPath "$INSTDIR"
  SetOverwrite on
  ClearErrors
  File /r "${BUNDLE}\*.*"
  IfErrors damaged
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\WorldForge"
  CreateShortcut "$SMPROGRAMS\WorldForge\WorldForge.lnk" "$INSTDIR\WorldForge.exe"
  CreateShortcut "$SMPROGRAMS\WorldForge\中文使用手册.lnk" "$INSTDIR\_internal\docs\manual.html"
  CreateShortcut "$SMPROGRAMS\WorldForge\卸载 WorldForge.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "WorldForge v1.1.0"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "1.1.0"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "Anno"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\WorldForge.exe"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" ${SIZEKB}
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  IfErrors damaged
  Goto done
damaged:
  MessageBox MB_ICONSTOP "安装未完成。请检查磁盘空间、目录权限并退出运行中的 WorldForge，再重试。" /SD IDOK
  Abort
done:
SectionEnd

Section /o "创建桌面快捷方式" Desktop
  CreateShortcut "$DESKTOP\WorldForge.lnk" "$INSTDIR\WorldForge.exe"
  WriteRegDWORD HKCU "${UNKEY}" "Desktop" 1
SectionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext current
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  StrCmp $0 "" wrong
  StrCmp $0 "$INSTDIR" ok
wrong:
  MessageBox MB_ICONSTOP "卸载位置与安装记录不一致，已停止操作。" /SD IDOK
  Abort
ok:
FunctionEnd

Section "Uninstall"
  ClearErrors
  Delete "$INSTDIR\WorldForge.exe"
  IfErrors 0 closed
  MessageBox MB_ICONSTOP "请先关闭 WorldForge 及导出任务，再重新卸载。" /SD IDOK
  Abort
closed:
  !include "${DELETE_LIST}"
  ReadRegDWORD $0 HKCU "${UNKEY}" "Desktop"
  StrCmp $0 "1" 0 +2
  Delete "$DESKTOP\WorldForge.lnk"
  Delete "$SMPROGRAMS\WorldForge\WorldForge.lnk"
  Delete "$SMPROGRAMS\WorldForge\中文使用手册.lnk"
  Delete "$SMPROGRAMS\WorldForge\卸载 WorldForge.lnk"
  RMDir "$SMPROGRAMS\WorldForge"
  DeleteRegKey HKCU "${UNKEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd

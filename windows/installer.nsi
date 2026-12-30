; Installer for one user. Needs no administrator rights. Built with makensis, also on Linux: see build.sh
Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!define APP "HYB AI"
!define EXE "HYB AI.exe"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\HYB AI"
Name "${APP}"
OutFile "dist\HYB-AI-Kurulum.exe"
InstallDir "$LOCALAPPDATA\Programs\HYB AI"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APP} ${VERSION}"
ManifestDPIAware true
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "HYB AI Kurulum"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Apache-2.0"
!define MUI_ICON "build\icon.ico"
!define MUI_UNICON "build\icon.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Turkish"
!insertmacro MUI_LANGUAGE "English"

!macro CloseApp
  nsExec::Exec 'taskkill /IM "${EXE}"'
  Sleep 1200
  nsExec::Exec 'taskkill /F /IM "${EXE}"'
  Sleep 400
!macroend

Function .onInit
  ; Always the same folder, because an update and the uninstaller empty it.
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\HYB AI"
FunctionEnd

Section
  !insertmacro CloseApp
  RMDir /r "$INSTDIR"
  SetOutPath "$INSTDIR"
  File /r "dist\win-unpacked\*.*"
  WriteUninstaller "$INSTDIR\Kaldir.exe"
  CreateShortcut "$SMPROGRAMS\HYB AI.lnk" "$INSTDIR\${EXE}"
  CreateShortcut "$DESKTOP\HYB AI.lnk" "$INSTDIR\${EXE}"
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegStr HKCU "${KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${KEY}" "Publisher" "HYB AI"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Kaldir.exe"'
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" $0
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

Function un.onInit
  ; Removes only a folder that really holds this app.
  IfFileExists "$INSTDIR\${EXE}" +2
  Abort
FunctionEnd

Section "Uninstall"
  !insertmacro CloseApp
  Delete "$DESKTOP\HYB AI.lnk"
  Delete "$SMPROGRAMS\HYB AI.lnk"
  RMDir /r "$INSTDIR"
  RMDir /r "$APPDATA\HYB AI"
  DeleteRegKey HKCU "${KEY}"
SectionEnd

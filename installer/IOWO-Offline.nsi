Unicode true
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor lzma
SetCompressorDictSize 32

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"

!ifndef PROJECT_ROOT
  !error "Build with Build-Installer.ps1 so PROJECT_ROOT is explicit."
!endif
!ifndef APP_VERSION
  !define APP_VERSION "0.3.14"
!endif
!define APP_EXE "IOWO Offline Registration ${APP_VERSION}.exe"
!define WEBVIEW_KEY "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
!ifdef TEST_INSTALLER
  !define PRODUCT_NAME "IOWO Installer Test"
  !define PRODUCT_KEY "Software\IOWO Offline Installer Test"
  !define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\IOWO Offline Installer Test"
  OutFile "${PROJECT_ROOT}\build\installer-test-setup.exe"
!else
  !define PRODUCT_NAME "IOWO Offline Registration"
  !define PRODUCT_KEY "Software\IOWO Offline Registration"
  !define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\IOWO Offline Registration"
  !ifdef UPDATE_ONLY
    OutFile "${PROJECT_ROOT}\dist\IOWO-Offline-Registration-Update.exe"
  !else
    OutFile "${PROJECT_ROOT}\dist\IOWO Offline Registration Setup ${APP_VERSION}.exe"
  !endif
!endif

Name "${PRODUCT_NAME} ${APP_VERSION}"
InstallDir "$LOCALAPPDATA\Programs\${PRODUCT_NAME}"
InstallDirRegKey HKCU "${PRODUCT_KEY}" "InstallDir"
BrandingText "IOWO District 4"
Icon "${PROJECT_ROOT}\build\installer-tools\setup.ico"
UninstallIcon "${PROJECT_ROOT}\build\installer-tools\setup.ico"
ShowInstDetails show
ShowUninstDetails show
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "${PRODUCT_NAME} Setup"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "FileDescription" "IOWO District 4 registration software installer"
VIAddVersionKey /LANG=1033 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "IOWO District 4"

!define MUI_ABORTWARNING
!ifdef UPDATE_ONLY
!define MUI_WELCOMEPAGE_TEXT "This will update your existing IOWO Offline Registration installation.$\r$\n$\r$\nFinish registration and printing, then close the software before continuing. Existing registrations, photos, passwords and backups are kept.$\r$\n$\r$\nFirst-time users should use the full setup installer instead."
!else
!define MUI_WELCOMEPAGE_TEXT "This will install IOWO Offline Registration and Desktop/Start Menu shortcuts for your Windows account.$\r$\n$\r$\nThe required Microsoft WebView2 runtime is included and will be installed only if missing. You do not need Python.$\r$\n$\r$\nClose the registration software before updating. Existing registrations, photos and backups are kept.$\r$\n$\r$\nClick Install on the next page to continue."
!endif
!define MUI_FINISHPAGE_TEXT "Installation is complete.$\r$\n$\r$\nOpen IOWO Offline Registration using its Desktop shortcut. On first use, create a software password, then sign in with the website event-admin password to download the active event. That first setup requires internet access.$\r$\n$\r$\nLater registration works from the downloaded event; transfers stay manual."
!ifndef TEST_INSTALLER
  !define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
  !define MUI_FINISHPAGE_RUN_NOTCHECKED
!endif
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "Remove the application and its shortcuts? Registrations, photos, passwords and backups in your separate local data folder will be kept."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Var RuntimeVersion

Function .onInit
  SetShellVarContext current
  SetRegView 64
  !ifdef UPDATE_ONLY
    ReadRegStr $0 HKCU "${PRODUCT_KEY}" "InstallDir"
    ${If} $0 == ""
    ${OrIfNot} ${FileExists} "$0\Uninstall.exe"
      MessageBox MB_OK|MB_ICONSTOP "Install the full IOWO Offline Registration setup first. This package only updates an existing installation." /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
  !endif
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "This installer requires Windows 10 or Windows 11 (64-bit, Intel/AMD)." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_OK|MB_ICONSTOP "This package is for 64-bit Intel/AMD Windows laptops. A separate build is required for 32-bit Windows or ARM laptops." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
FunctionEnd

Function FindWebViewRuntime
  StrCpy $RuntimeVersion ""
  SetRegView 32
  ReadRegStr $RuntimeVersion HKLM "${WEBVIEW_KEY}" "pv"
  ${If} $RuntimeVersion == ""
  ${OrIf} $RuntimeVersion == "0.0.0.0"
    ReadRegStr $RuntimeVersion HKCU "${WEBVIEW_KEY}" "pv"
  ${EndIf}
  ${If} $RuntimeVersion == ""
  ${OrIf} $RuntimeVersion == "0.0.0.0"
    SetRegView 64
    ReadRegStr $RuntimeVersion HKCU "${WEBVIEW_KEY}" "pv"
  ${EndIf}
  ${If} $RuntimeVersion == ""
  ${OrIf} $RuntimeVersion == "0.0.0.0"
    SetRegView 64
    ReadRegStr $RuntimeVersion HKLM "${WEBVIEW_KEY}" "pv"
  ${EndIf}
  SetRegView 64
FunctionEnd

Section "Microsoft WebView2 runtime" SEC_RUNTIME
  SectionIn RO
  Call FindWebViewRuntime
  ${If} $RuntimeVersion != ""
  ${AndIf} $RuntimeVersion != "0.0.0.0"
    DetailPrint "Microsoft WebView2 is already installed ($RuntimeVersion)."
  ${Else}
    !ifdef UPDATE_ONLY
      MessageBox MB_OK|MB_ICONSTOP "Microsoft WebView2 is missing. Run the full setup installer to repair the application requirements." /SD IDOK
      SetErrorLevel 2
      Abort
    !else
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"
    DetailPrint "Preparing the included Microsoft WebView2 runtime..."
    ; Both executable payloads are already compressed; store them unchanged.
    SetCompress off
    File /oname=MicrosoftEdgeWebView2RuntimeInstallerX64.exe "${PROJECT_ROOT}\build\installer-prerequisites\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
    SetCompress auto
    DetailPrint "Installing Microsoft WebView2. This may take a few minutes..."
    ExecWait '"$PLUGINSDIR\MicrosoftEdgeWebView2RuntimeInstallerX64.exe" /silent /install' $0
    Call FindWebViewRuntime
    ${If} $RuntimeVersion == ""
    ${OrIf} $RuntimeVersion == "0.0.0.0"
      MessageBox MB_OK|MB_ICONSTOP "Microsoft WebView2 installation was not completed (Windows result: $0). Restart Windows if requested, then run this installer again. Your registrations have not been changed." /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
    !endif
  ${EndIf}
SectionEnd

Section "IOWO Offline Registration" SEC_APP
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetCompress off
  File "${PROJECT_ROOT}\dist\${APP_EXE}"
  SetCompress auto
  File "${PROJECT_ROOT}\README.md"
  File /oname=Getting-started.txt "${PROJECT_ROOT}\installer\Getting-started.txt"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\${PRODUCT_NAME}.lnk" "$INSTDIR\${APP_EXE}"
  CreateShortcut "$SMPROGRAMS\${PRODUCT_NAME}.lnk" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKCU "${PRODUCT_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "IOWO District 4"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE},0"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" 41000
  DetailPrint "Application and shortcuts installed. Existing registration data was kept."
SectionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Section "Uninstall"
  ; Only named application files are removed. Never recurse or touch runtime data.
  Delete "$DESKTOP\${PRODUCT_NAME}.lnk"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}.lnk"
  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\Getting-started.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  DeleteRegKey HKCU "${PRODUCT_KEY}"
  DetailPrint "Application removed. Registration data and the shared Microsoft runtime were kept."
SectionEnd

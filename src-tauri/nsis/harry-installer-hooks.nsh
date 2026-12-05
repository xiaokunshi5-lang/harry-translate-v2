; HARRY Translate Windows NSIS hooks.
; - Tauri config covers the maintenance page. The preinstall hook also checks
;   the installed version, because silent installs bypass that page.
; - Install/uninstall refuse while Sidecar is alive; no process-name killing.
; - HARRY user data is not deleted by this hook. The Tauri uninstall checkbox
;   removes the Tauri bundle directories, including the WebView2 profile.
;   The custom English label describes that scope. A native-handle-anchored deletion flow is future work.

!include LogicLib.nsh

Var HarrySidecarProbe
Var HarryInstalledVersion

!macro HarryAbortIfSidecarRunning Phase
  nsis_tauri_utils::FindProcessCurrentUser "harry-sidecar.exe"
  Pop $HarrySidecarProbe
  ${If} $HarrySidecarProbe = 0
    IfSilent HarrySidecarSilent_${Phase} 0
    MessageBox MB_OK|MB_ICONSTOP "HARRY Translate Sidecar is still running. Exit the application and retry. The installer will not terminate processes."
    Abort
    HarrySidecarSilent_${Phase}:
      SetErrorLevel 2
      Abort
  ${EndIf}
!macroend

!macro HarryRejectDowngrade
  ReadRegStr $HarryInstalledVersion SHCTX "${UNINSTKEY}" "DisplayVersion"
  ${If} $HarryInstalledVersion != ""
    nsis_tauri_utils::SemverCompare "${VERSION}" "$HarryInstalledVersion"
    Pop $HarryInstalledVersion
    ${If} $HarryInstalledVersion = -1
      IfSilent HarryDowngradeSilent 0
      MessageBox MB_OK|MB_ICONSTOP "A newer HARRY Translate version is already installed."
      Abort
      HarryDowngradeSilent:
        SetErrorLevel 3
        Abort
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro HarryRejectDowngrade
  !insertmacro HarryAbortIfSidecarRunning PreInstall
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ${IfNot} ${FileExists} "$INSTDIR\harry-sidecar.exe"
    IfSilent HarryPostInstallMissingSilent 0
    MessageBox MB_OK|MB_ICONSTOP "Installation incomplete: harry-sidecar.exe was not found. Download the installer again."
    Abort
    HarryPostInstallMissingSilent:
      SetErrorLevel 2
      Abort
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro HarryAbortIfSidecarRunning PreUninstall
!macroend

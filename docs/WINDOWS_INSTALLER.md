# Windows Installer Contract

## Scope

This document describes the Windows NSIS installer behavior implemented in
`src-tauri/tauri.windows.conf.json`,
`src-tauri/nsis/harry-installer-hooks.nsh`, and
`src-tauri/nsis/languages/English.nsh`.

It does not replace physical Windows verification. Installation, upgrade,
uninstall, SmartScreen and WebView2 behavior still require a Windows 10/11 x64
host.

## Downgrade policy

`bundle.windows.allowDowngrades` is set to `false`.

Tauri's current schema documents `allowDowngrades` with a default of `true`
(`tauri-cli-2.9.4/config.schema.json`, `allowDowngrades` definition). The
generated NSIS template therefore emits `ALLOWDOWNGRADES "true"` unless the
application overrides it. The Windows config now overrides it to `false`.

The installer rejects installing an older version over a newer installation.
The user must remove the newer installation first, or install a newer build.

## Sidecar process check

The installer and uninstaller check for `harry-sidecar.exe` with
`nsis_tauri_utils::FindProcessCurrentUser`.

If the Sidecar is alive, the installer or uninstaller shows a blocking message
and aborts. It does not kill processes by name. The user must exit HARRY
Translate and retry.

This is intentionally a refusal path, not a cleanup path. It avoids terminating
an unrelated process that happens to share the Sidecar executable name.

## Uninstall checkbox scope

The Tauri uninstaller checkbox is relabeled through a small custom English
language file:

`Delete Tauri/WebView2 cache only (HARRY user data is kept)`

The custom file contains the current 27 Tauri English messages with only
`deleteAppData` changed. It does not copy the NSIS installer template.

The install hook intentionally does not implement user-data deletion. The
application data directory:

`%LOCALAPPDATA%\HARRY Translate Data`

is always retained by the installer, whether the checkbox is selected or not.
The Tauri-generated uninstaller may remove its own bundle-id cache directories
and registry entries; those are not the HARRY user-data directory.

A path-based recursive delete was rejected because the reparse-point check and
the later path-based read/delete are subject to a path race, and the
intermediate AppData ancestors are not held by a native handle. A future
deletion implementation must anchor the target and ancestors with native
handles, define the exact UI interaction, and pass physical tests before it is
enabled.

## Installed sidecar check

After installation, the hook verifies that `$INSTDIR\harry-sidecar.exe` exists.
If it is missing, the installer reports an incomplete installation and aborts.

## Required physical tests

- Install on a clean Windows 11 x64 user profile.
- Install with an existing newer version and confirm downgrade rejection.
- Upgrade N -> N+1 and confirm `HARRY Translate Data` is preserved.
- Start the Sidecar without the host, then run install and uninstall; confirm
  both refuse and do not kill the process.
- Uninstall with the checkbox cleared; confirm Tauri cache and
  `HARRY Translate Data` behavior matches this document.
- Uninstall with the checkbox selected; confirm only Tauri/WebView2 cache is
  removed and `HARRY Translate Data` is retained.
- Uninstall with `/UPDATE`; confirm `HARRY Translate Data` is retained.

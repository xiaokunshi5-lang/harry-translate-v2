# ADR-024: Windows 10/11 x64 parity and dual-platform synchronization

- **Status**: Accepted design; W1-W6 implementation is in progress; macOS automated and contract gates must be rerun after each stage, and Windows-host execution remains pending
- **Date**: 2026-12-03
- **Decision owner**: user-authorized dual-platform Windows parity sync
- **Baseline reference**: `v2.0-r18.1-ready` (internal version `0.2.1`)
- **Related**: `ADR-001`, `ADR-008`, `ADR-009`, `ADR-015`, `ADR-016`, `ADR-017`, `ADR-018`, `ADR-019`, `ADR-020`, `ADR-021`, `ADR-022`, `ADR-023`

## Background

`ADR-001` (`F-03` and `R-02` in `PROJECT_CONTRACT.md`) originally enforced a temporary Mac-only exclusion so the project could deliver R01 through R18.1 cleanly on Apple Silicon macOS without split-platform drift. By `v2.0-r18.1-ready`, the macOS product established the authoritative architecture and user-accepted invariants:

- Single subtitle overlay window (`MAX_OVERLAY_WINDOWS = 1`) with zero internal buttons/links, click-through escape via system tray and native settings window, and R18.1 `collapsed` -> `expanded` resize normalization;
- Quiet cold start (`overlay` hidden, `realtime_enabled = false`, `manager.paused = true`), single authoritative `role="switch"` realtime toggle, native `settings` window lifecycle, and controlled exit reaping Sidecar and audio;
- `qwen3.8*` zero top-level `turn_detection`, `session.finish` <= 250 ms, `<400>` fallback, 10s/4s PING/PONG, 10s `RecoveryContinuity`, physical-mic-only AGC, and `SingleSessionCleaner` bounded 12-sentence state;
- Curated <= 250 glossary (2 packs, 4096 B / 6144 B wire budget), `QuickTermBar`, zero red highlights, zero UI sound/`AudioContext`, zero `useSubtitleTail`, and zero Token/`usage`/cost fields;
- Ordinary closable `summary` window (`window.close()` without dynamic `NSPanel` conversion) and deferred R16 user-facing MD/SRT/JSON download/open.

Meanwhile, Windows 10/11 x64 support was either absent or referenced obsolete early plans (`18,517`-word 15-pack glossary, 2-3 multi-window `SessionPool`, `240ms server_vad`, `80ms` hover-unlock capsule, `wmic`, browser-only settings escape). On 2026-12-03, the user authorized lifting the temporary Mac-only exclusion (`F-03`/`R-02`) to bring Windows 10/11 x64 into full architectural parity with R18.1 while preserving every Mac invariant and historical tag.

## Decision

1. **Supersede the temporary Mac-only Windows exclusion**:
   - `ADR-001` in-place single-repository evolution and historical Mac tags (`v2.0-mac-ready`, `v2.0-r18-ready`, `v2.0-r18.1-ready`, `v2.0-p4-stable`, `v2.0-p5-stable`, `checkpoint-*`) remain untouched.
   - Windows 10/11 (`x86_64-pc-windows-msvc`) is brought into strict parity with R18.1 inside the same repository without duplicating business logic or relaxing any Mac gate.
2. **Backend & Python runtime parity (`app/`, `scripts/`)**:
   - Replace top-level `import fcntl` crashers in `app/main.py` and `app/transcript_exporter.py` with lazy platform-guarded file locking via `app/platform_io.py` (`fcntl.flock` on POSIX; dedicated `*.lock` + 1-byte `seek(0)` + `msvcrt.locking` on `win32`) plus bounded `os.replace` retry on Windows sharing violations (`WinError 5/32`) and NTFS-safe export filenames.
   - Read `.env`, `.env.example`, and JSON config/glossary/catalog/state files with `encoding="utf-8-sig"` so UTF-8 BOMs on Windows never break keys or parsing.
   - Resolve frozen writable `PROJECT_ROOT` via `HARRY_PROJECT_ROOT` -> portable marker -> `%LOCALAPPDATA%\HARRY Translate` on Windows (`~/Library/Application Support/HARRY Translate` on macOS), keeping `BUNDLE_ROOT` (`sys._MEIPASS`) for bundled read-only assets.
   - Use `SO_EXCLUSIVEADDRUSE` and diagnostic `WinError 10013/10048` messages in port scanning, `OpenProcess` + `GetExitCodeProcess` for Windows PID liveness, `signal.SIGBREAK`, and `platform` + `ms-settings:privacy-microphone` guidance in `/api/health`.
   - Keep `pyproject.toml`, `uv.lock`, and `requirements.lock` unchanged with pure `sounddevice==0.5.6` (no `pyaudio`/`PyAudioWPatch`). On Windows, `probe_system_audio` and `AudioLanguagePanel` guide Stereo Mix / VB-Audio Virtual Cable and explicitly record native per-app WASAPI Process Loopback as deferred (matching macOS Core Audio Process Tap status).
   - Provide CRLF `.bat`/`.ps1` launchers and tooling (`启动同传.bat`, `启动桌面悬浮窗.bat`, `切换API_Key.bat`, `scripts/bootstrap_windows.ps1`, `scripts/rollback.ps1`, `scripts/rollback.bat`, `scripts/watchdog_gate.py`, `scripts/windows/package-windows*.ps1`) with `PYTHONUTF8=1`, `chcp 65001`, and zero `wmic`.
3. **Tauri v2 & Win32 native parity (`src-tauri/`)**:
   - Move `tauri-plugin-single-instance` to cross-platform `[dependencies]` while keeping `tauri-nspanel` macOS-only and keeping `windows-sys` out of `Cargo.toml` by encapsulating Win32 FFI in `src-tauri/src/windows/windows_native.rs`.
   - Keep `native.rs::macos` (`HarrySubtitlePanel`, `HarrySummaryPanel`, `orderFrontRegardless`/`orderOut`, `window.close()`) 100% intact and isolate bare Win32 show/hide calls in `windows_native.rs` (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | HWND_TOPMOST`, preserving `WS_EX_LAYERED | WS_EX_TRANSPARENT`, `ShowWindow(SW_SHOWNOACTIVATE)` / `SW_HIDE`, `SPI_GETWORKAREA` + DPI conversion, dynamic `scale_factor()` on `Moved`, `SetForegroundWindow` for single-instance focus restore).
   - Add `CREATE_NO_WINDOW` and `.exe` / `.venv-v2\Scripts\python.exe` resolution in `sidecar.rs`, cross-platform `beforeDevCommand`/`beforeBuildCommand` in `tauri.conf.json`, `tauri.windows.conf.json` (NSIS + `downloadBootstrapper`), and `icons/icon.ico`.
4. **Frontend UI & documentation parity (`frontend/`, `*.md`, `docs/`)**:
   - Add `frontend/src/lib/platform.ts` so `SettingsView`, `AudioLanguagePanel`, `SubtitlePanel`, and `QuickTermBar` adapt platform labels, shortcuts (`Ctrl+Shift+G` vs `⌘⇧G`), tray wording (`系统托盘` vs `菜单栏托盘`), and loopback guidance (`Stereo Mix` / `VB-Audio Virtual Cable` vs `BlackHole 2ch`) without changing macOS appearance or behavior.
   - Add `"Segoe UI"`, `"Microsoft YaHei UI"`, `"Microsoft YaHei"` fallbacks to `frontend/src/styles/theme.css` and dynamic scrollbar width exclusion in `overlayContentDrag.ts` for classic 17px Windows scrollbars.
   - Keep `GENERAL_DIAGNOSTICS` and R16 MD/SRT/JSON user export deferral (`ADR-017`) consistent across both platforms.
   - Update repository docs (`README.md`, `INSTALL.md`, `USER_GUIDE.md`, `TUTORIAL.md`, `TROUBLESHOOTING.md`, `TECHNICAL_ARCHITECTURE.md`) and `tests/unit/test_contract_and_config.py` / `tests/unit/test_public_release_hygiene.py` for dual-platform coverage with zero personal paths.
5. **Dual-track Windows packaging & honest verification boundary**:
   - `scripts/windows/package-windows.ps1` builds unsigned NSIS installers by default (`unsigned_local`) and supports optional local `WINDOWS_SIGN_THUMBPRINT` Authenticode signing without storing certificates in the repo.
   - Verification performed on a macOS host covers Python unit/core/soak/mock tests, Ruff/compileall, Vitest/TypeScript/Vite build, macOS `cargo test`/`cargo build`, Markdown link checks, and static checks on `.bat`/`.ps1`/Win32 logic. Real Windows 10/11 x64 compilation (`x86_64-pc-windows-msvc`), WebView2/Win32 GUI, WASAPI hardware capture, NSIS/portable packaging, Authenticode signing, and SmartScreen cold start remain explicitly marked unverified until executed on a Windows host.

## Consequences

- Both macOS Apple Silicon and Windows 10/11 x64 share one codebase, one contract, and identical runtime invariants (`MAX_OVERLAY_WINDOWS = 1`, quiet start, <= 250 glossary, zero red highlights, zero UI sound, zero Token/`usage`, R18.1 resize fix).
- All Mac-only exclusion assertions in `tests/unit/` are evolved into dual-platform contract checks without adding test skips (`@pytest.mark.skip*` / `@unittest.skip*`) or relaxing thresholds.
- Deferred capabilities remain explicitly deferred on both platforms: MD/SRT/JSON user download/open (`ADR-017`), native Core Audio Process Tap / per-app WASAPI Process Loopback, and commercial Apple Developer ID / Windows Authenticode certificate verification.

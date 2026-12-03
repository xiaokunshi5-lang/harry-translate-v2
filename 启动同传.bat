@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
cd /d "%ROOT_DIR%"

set "EXTRA_ARGS="
if /I "%~1"=="--legacy" (
    set "EXTRA_ARGS=-Legacy"
    shift
) else if /I "%~1"=="--desktop" (
    set "EXTRA_ARGS=-Desktop"
    shift
) else if /I "%~1"=="--check-only" (
    set "EXTRA_ARGS=-CheckOnly"
    shift
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT_DIR%\scripts\bootstrap_windows.ps1" %EXTRA_ARGS% %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [错误] 启动失败，退出码: %EXIT_CODE%
    pause
)
exit /b %EXIT_CODE%

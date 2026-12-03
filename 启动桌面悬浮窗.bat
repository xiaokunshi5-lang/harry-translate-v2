@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
cd /d "%ROOT_DIR%"

powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT_DIR%\scripts\bootstrap_windows.ps1" -Desktop %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [错误] 桌面悬浮窗启动失败，退出码: %EXIT_CODE%
    pause
)
exit /b %EXIT_CODE%

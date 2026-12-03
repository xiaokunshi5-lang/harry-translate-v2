@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
cd /d "%ROOT_DIR%"

set "KEY_SCRIPT=%ROOT_DIR%\legacy\v1\switch_key.py"
if not exist "%KEY_SCRIPT%" (
    echo [错误] 缺少 legacy\v1\switch_key.py
    pause
    exit /b 1
)

if exist "%ROOT_DIR%\.venv-v2\Scripts\python.exe" (
    "%ROOT_DIR%\.venv-v2\Scripts\python.exe" "%KEY_SCRIPT%" %*
) else if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    "%ROOT_DIR%\.venv\Scripts\python.exe" "%KEY_SCRIPT%" %*
) else (
    where py >nul 2>nul
    if %ERRORLEVEL%==0 (
        py -3.12 "%KEY_SCRIPT%" %*
    ) else (
        python "%KEY_SCRIPT%" %*
    )
)

set "EXIT_CODE=%ERRORLEVEL%"
echo.
echo ----------------------------------------------------------
pause
exit /b %EXIT_CODE%

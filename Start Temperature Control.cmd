@echo off
setlocal
cd /d "%~dp0"
set "PAWS_PORT=COM3"
if not "%~1"=="" set "PAWS_PORT=%~1"
choice /C YN /N /M "Enable heater power during warmup and gameplay? Type Y to continue, N to exit: "
if errorlevel 2 exit /b 0
if not errorlevel 1 exit /b 1
python ProjectYourHappyPaws.py --temperature-hardware "%PAWS_PORT%" --enable-heat
if errorlevel 1 (
    pause
    exit /b 1
)

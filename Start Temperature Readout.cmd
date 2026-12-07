@echo off
setlocal
cd /d "%~dp0"
set "PAWS_PORT=COM3"
if not "%~1"=="" set "PAWS_PORT=%~1"
python ProjectYourHappyPaws.py --temperature-hardware "%PAWS_PORT%"
if errorlevel 1 (
    pause
    exit /b 1
)

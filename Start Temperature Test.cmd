@echo off
setlocal
call "%~dp0Start Temperature Control.cmd" "%~1" --simulate-motor
exit /b %ERRORLEVEL%

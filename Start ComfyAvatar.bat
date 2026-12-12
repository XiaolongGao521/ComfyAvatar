@echo off
rem Double-click this file: the first time it sets up ComfyAvatar, after that it starts it.
setlocal
cd /d "%~dp0"
title ComfyAvatar
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\bootstrap.ps1" %*
if errorlevel 1 (
  echo.
  echo ComfyAvatar stopped with a problem: the message above says what.
  echo Press any key to close this window.
  pause >nul
)
endlocal

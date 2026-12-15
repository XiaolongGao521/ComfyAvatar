@echo off
title ComfyAvatar setup
cd /d "%~dp0"
if not exist "%~dp0installer\install.ps1" (
  echo.
  echo  This file was started without the rest of its folder, most likely from inside the ZIP.
  echo.
  echo    1. Close this window.
  echo    2. Right-click the ZIP file and choose "Extract All...".
  echo    3. Open the new folder and double-click "Install ComfyAvatar" there.
  echo.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*

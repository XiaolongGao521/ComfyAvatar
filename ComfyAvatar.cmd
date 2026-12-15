@echo off
title ComfyAvatar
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
rem Without anything behind it: the window, at Start here. With something (-Menu, -Run test): the text menu.
if "%~1"=="" "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" -Guide
if not "%~1"=="" "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\menu.ps1" %*

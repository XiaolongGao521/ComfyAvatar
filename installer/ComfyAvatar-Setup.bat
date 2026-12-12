@echo off
rem ComfyAvatar setup in one file: download this, double-click it.
rem It puts ComfyAvatar into your user folder (%USERPROFILE%\ComfyAvatar) and starts it; the page
rem that opens then installs ComfyUI and the models you pick. Later, start ComfyAvatar from the
rem desktop shortcut (or run this file again).
setlocal
title ComfyAvatar setup
set "CA_DEST=%USERPROFILE%\ComfyAvatar"
set "CA_ZIP=https://github.com/XiaolongGao521/ComfyAvatar/archive/refs/heads/main.zip"
if exist "%CA_DEST%\Start ComfyAvatar.bat" goto start
if exist "%CA_DEST%" (
  echo The folder %CA_DEST% already exists but holds no ComfyAvatar.
  echo Rename or delete it, then run this file again.
  goto failed
)
echo Downloading ComfyAvatar into %CA_DEST% ...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12; $tmp = Join-Path $env:TEMP ('comfyavatar-' + [guid]::NewGuid()); New-Item -ItemType Directory -Path $tmp | Out-Null; $zip = Join-Path $tmp 'comfyavatar.zip'; Invoke-WebRequest -UseBasicParsing -Uri $env:CA_ZIP -OutFile $zip; Expand-Archive -Path $zip -DestinationPath (Join-Path $tmp 'x'); $src = Get-ChildItem (Join-Path $tmp 'x') | Select-Object -First 1; Move-Item -Path $src.FullName -Destination $env:CA_DEST; Remove-Item -Recurse -Force $tmp"
if errorlevel 1 (
  echo Could not download ComfyAvatar. Check the internet connection and run this file again.
  goto failed
)
:start
call "%CA_DEST%\Start ComfyAvatar.bat"
exit /b %errorlevel%
:failed
echo Press any key to close this window.
pause >nul
exit /b 1

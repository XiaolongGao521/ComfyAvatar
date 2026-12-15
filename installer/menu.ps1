<#
The ComfyAvatar menu: what the desktop shortcut (ComfyAvatar.cmd) opens.

  -Run test       make the test picture (sets\first-picture.json) and show it, then stop
  -Run check      say which model files each stage still needs, then stop
  -NoOpen         with -Run test: print where the picture is instead of opening it
#>
[CmdletBinding()]
param([string]$Run, [switch]$NoOpen)

$ErrorActionPreference = 'Stop'
if ($NoOpen) {   # the setup window reads what this prints
    [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
    $env:PYTHONUTF8 = '1'
    $env:PYTHONUNBUFFERED = '1'
}
. (Join-Path $PSScriptRoot 'common.ps1')
$App = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $App

function Get-Settings {
    # config.json with config.local.json over it: the ComfyUI folder, its Python and the port.
    $cfg = @{ comfy_dir = $null; python = $null; port = 8189; output_dir = $null }
    foreach ($name in @('config.json', 'config.local.json')) {
        $path = Join-Path $App $name
        if (Test-Path -LiteralPath $path) {
            $c = Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json
            foreach ($key in @('comfy_dir', 'python', 'port', 'output_dir')) { if ($c.$key) { $cfg[$key] = $c.$key } }
        }
    }
    if (-not $cfg.python -and $cfg.comfy_dir) { $cfg.python = Join-Path $cfg.comfy_dir '.venv\Scripts\python.exe' }
    $cfg
}

$cfg = Get-Settings
if (-not $cfg.python -or -not (Test-Path -LiteralPath $cfg.python)) {
    Write-Host 'ComfyAvatar is not installed yet: double-click "Install ComfyAvatar" in this folder first.' -ForegroundColor Yellow
    if (-not $Run) { Read-Host 'Press Enter to close' | Out-Null }
    exit 1
}
$Py = $cfg.python
$Comfy = $cfg.comfy_dir
$SetsOut = if ($cfg.output_dir) { Join-Path $cfg.output_dir 'sets' } else { Join-Path $Comfy 'output\sets' }

function Invoke-Avatar([string[]]$Arguments) {
    (Start-Native $Py (@('avatar.py') + $Arguments) $App) -eq 0
}

function Show-Newest([string]$Folder) {
    $pic = Get-ChildItem -LiteralPath $Folder -Filter *.png -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
    if ($pic) { Write-Host "Picture: $($pic.FullName)"; if (-not $NoOpen) { Invoke-Item -LiteralPath $pic.FullName } }
}

function Start-TestPicture {
    Write-Host 'Making one test picture. The first one takes a minute or two while ComfyUI starts and loads the model.' -ForegroundColor Cyan
    $folder = Join-Path $SetsOut 'first-picture'
    # One that is there stays, unless another model is in use now: then it is kept in a folder of its own and a new one is made.
    if (-not (Invoke-Avatar @('run', 'sets\first-picture.json', '--no-sheet', '--again'))) {
        Write-Host 'The test picture was not made: the lines above say why. "Check the installation" lists what is missing.' -ForegroundColor Red
        return $false
    }
    Show-Newest $folder
    $true
}

function Start-Photoset {
    $sets = @(Get-ChildItem -LiteralPath (Join-Path $App 'sets') -Filter *.json | Where-Object { $_.BaseName -ne 'first-picture' })
    if (-not $sets) { Write-Host 'No set files in the sets folder.'; return }
    for ($i = 0; $i -lt $sets.Count; $i++) {
        $count = try { (Get-Content -Raw -Encoding UTF8 -LiteralPath $sets[$i].FullName | ConvertFrom-Json).count } catch { '?' }
        Write-Host ("  {0}  {1} ({2} pictures)" -f ($i + 1), $sets[$i].BaseName, $count)
    }
    $pick = Read-Host 'Which set? (number)'
    $n = 0
    if (-not [int]::TryParse($pick, [ref]$n) -or $n -lt 1 -or $n -gt $sets.Count) { Write-Host 'No set chosen.'; return }
    $set = $sets[$n - 1]
    $how = Read-Host 'How many pictures? (Enter = all of the set)'
    $runArgs = @('run', "sets\$($set.Name)")
    $k = 0
    if ([int]::TryParse($how, [ref]$k) -and $k -gt 0) { $runArgs += @('--count', "$k") }
    [void](Invoke-Avatar $runArgs)
    $folder = Join-Path $SetsOut $set.BaseName
    if (Test-Path -LiteralPath $folder) { Invoke-Item -LiteralPath $folder }
}

function Open-Setup([string]$Page) {
    # The setup window, until it is closed (it has a hidden console of its own); then the settings it may have changed.
    $line = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-STA', '-File', (Join-Path $PSScriptRoot 'install.ps1'), '-Hosted') + @($Page | Where-Object { $_ }) |
        ForEach-Object { Format-Arg $_ }) -join ' '
    Write-Host 'The setup window opens. This menu goes on when you close it.'
    Start-Process -FilePath $PowerShellExe -ArgumentList $line -WorkingDirectory $App -WindowStyle Hidden -Wait
}

function Start-ComfyUI {
    if (-not (Test-Path -LiteralPath (Join-Path $Comfy 'main.py'))) {
        Write-Host "No main.py in ${Comfy}: start your ComfyUI the way you usually do." -ForegroundColor Yellow
        return
    }
    # The port of the config: ComfyAvatar's commands then use this ComfyUI instead of starting a second one.
    Start-Process -FilePath $Py -ArgumentList @('main.py', '--listen', '127.0.0.1', '--port', "$($cfg.port)", '--auto-launch') -WorkingDirectory $Comfy
    Write-Host "ComfyUI is starting in its own window and opens in the browser (http://127.0.0.1:$($cfg.port)). Close that window to stop it."
}

function Open-CommandWindow {
    $py = $Py.Replace("'", "''")
    $app = $App.Replace("'", "''")
    $text = @"
Set-Location '$app'
function avatar { & '$py' avatar.py @args }
function studio { & '$py' studio.py @args }
Write-Host 'ComfyAvatar commands: avatar check, avatar run sets\day-out.json --count 6, avatar models, studio status, studio review ...'
Write-Host 'avatar -h and studio -h list them all; the README explains each one.'
"@
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($text))
    Start-Process -FilePath $PowerShellExe -ArgumentList @('-NoExit', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded) -WorkingDirectory $App
}

if ($Run -eq 'test') { if (Start-TestPicture) { exit 0 } else { exit 1 } }
if ($Run -eq 'check') { if (Invoke-Avatar @('check')) { exit 0 } else { exit 1 } }
if ($Run) { Write-Host "Unknown -Run '$Run' (test or check)."; exit 2 }

$Host.UI.RawUI.WindowTitle = 'ComfyAvatar'
while ($true) {
    Write-Host ''
    Write-Host 'ComfyAvatar' -ForegroundColor White
    Write-Host '  1  Make a test picture'
    Write-Host '  2  Make a photoset'
    Write-Host '  3  Open the pictures folder'
    Write-Host '  4  Open ComfyUI in the browser'
    Write-Host '  5  Check the installation'
    Write-Host '  6  Add model packs (opens the setup window)'
    Write-Host '  7  Models in use (choose what pictures, clips and accounts are made with)'
    Write-Host '  8  Models on this PC (where they are, to remove them)'
    Write-Host '  9  Open a command window (avatar.py, studio.py)'
    Write-Host '  0  Close'
    $choice = Read-Host 'Choose'
    switch ($choice.Trim()) {
        '1' { [void](Start-TestPicture) }
        '2' { Start-Photoset }
        '3' { New-Item -ItemType Directory -Force $SetsOut | Out-Null; Invoke-Item -LiteralPath $SetsOut }
        '4' { Start-ComfyUI }
        '5' { [void](Invoke-Avatar @('check')) }
        '6' { Open-Setup; $cfg = Get-Settings }
        '7' { Open-Setup '-InUse'; $cfg = Get-Settings }
        '8' { Open-Setup '-Models'; $cfg = Get-Settings }
        '9' { Open-CommandWindow }
        '0' { exit 0 }
        default { Write-Host 'Type a number from the list.' }
    }
}

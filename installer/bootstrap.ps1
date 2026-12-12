# First start: fetch the two tools ComfyAvatar needs, both into the .tools folder next to it
# (uv, and a Python of its own through uv). Every start: open the ComfyAvatar page.
# Started by "Start ComfyAvatar.bat"; nothing here changes the rest of the computer.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes Invoke-WebRequest very slow
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root ".tools"
$PyVersion = "3.12"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools "python"
$env:UV_CACHE_DIR = Join-Path $Tools "uv-cache"
$env:UV_PYTHON_PREFERENCE = "only-managed"
$env:PYTHONUTF8 = "1"

function Fail([string]$Message) {
    Write-Host ""
    Write-Host "Problem: $Message" -ForegroundColor Red
    exit 1
}

# A program's output with its error stream dropped. (Windows PowerShell turns redirected error
# output into errors of its own, so the redirect runs with "Continue".)
function Get-Output([string]$Exe, [string[]]$Arguments) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $out = & $Exe @Arguments 2>$null } finally { $ErrorActionPreference = $old }
    if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
    return ([string]($out | Select-Object -Last 1)).Trim()
}

try {
    $uv = Join-Path $Tools "uv\uv.exe"
    if (-not (Test-Path $uv)) {
        Write-Host "First start: getting the installer tool (uv, about 20 MB)..."
        $arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "aarch64" } else { "x86_64" }
        $asset = "uv-$arch-pc-windows-msvc.zip"
        $base = "https://github.com/astral-sh/uv/releases/latest/download"
        $dl = Join-Path $Tools "download"
        New-Item -ItemType Directory -Force -Path $dl | Out-Null
        $zip = Join-Path $dl $asset
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$asset" -OutFile $zip
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$asset.sha256" -OutFile "$zip.sha256"
        $want = ((Get-Content -Raw "$zip.sha256").Trim() -split '\s+')[0]
        $have = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash
        Remove-Item "$zip.sha256"
        if ($have.ToLower() -ne $want.ToLower()) {
            Remove-Item $zip
            Fail "the download of uv was damaged. Start ComfyAvatar again."
        }
        Expand-Archive -Force -Path $zip -DestinationPath (Join-Path $Tools "uv")
        Remove-Item $zip
    }

    $py = Get-Output $uv @("python", "find", $PyVersion)
    if (-not $py) {
        Write-Host "First start: getting Python $PyVersion for ComfyAvatar (about 30 MB)..."
        & $uv python install $PyVersion
        if ($LASTEXITCODE -ne 0) { Fail "could not get Python. Check the internet connection and start ComfyAvatar again." }
        $py = Get-Output $uv @("python", "find", $PyVersion)
        if (-not $py) { Fail "Python was installed but cannot be found. Start ComfyAvatar again." }
    }

    $env:COMFYAVATAR_UV = $uv
    & $py (Join-Path $Root "avatar.py") app @args
    exit $LASTEXITCODE
}
catch {
    Fail $_.Exception.Message
}

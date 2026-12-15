<#
ComfyAvatar setup. Double-click "Install ComfyAvatar.cmd" (in the folder above this one) to run it.

It shows one window (window.ps1, window.xaml): a guide from the install to the first pictures, where ComfyUI goes,
which model packs to download and which model files are already on this PC. Install then runs this script a second time, hidden, as the worker
that does the steps below, and the window shows its progress: uv and Python, ComfyUI, the PyTorch build
that suits the NVIDIA driver, ComfyUI's packages, the chosen models, config.local.json and a ComfyAvatar
shortcut on the desktop.
Everything lands in this folder (runtime\ and ComfyUI\), so deleting the folder removes it all.
Run it again at any time: what is there is kept, an interrupted download goes on where it stopped,
and the window offers the packs not installed yet.

Without the window (all optional):
  -Yes                    install without the window and without questions
  -Packs stills,anime     the packs to install (none: no models)
  -ComfyDir D:\ComfyUI    use this ComfyUI (a folder with main.py) instead of installing one
  -NewComfy               install a ComfyUI in this folder even if the settings name another one
  -Reuse D:\old\models    a folder with model files already on this PC: they are linked or copied, not downloaded.
                          Several folders: "D:\one|E:\two". Other ComfyUI folders are found without it.
  -NoShortcut             no desktop shortcut
  -ListModels             list the model files on this PC and where they are, then stop
Windows:
  -Guide                  open the window at Start here (ComfyAvatar.cmd and the desktop shortcut do this)
  -Models                 open the window at its list of installed models
  -InUse                  open the window where the models to use are chosen
  -Preview folder         draw every page of the window into pictures there and stop (for testing)
  -Theme light|dark|contrast   the window's colours (default: as Windows is set)
Used by the window itself: -Hosted, -Events, -SkipFile.
#>
[CmdletBinding()]
param(
    [string[]]$Packs,
    [string]$ComfyDir,
    [switch]$NewComfy,
    [string[]]$Reuse,
    [switch]$Yes,
    [switch]$NoShortcut,
    [switch]$ListModels,
    [switch]$Guide,
    [switch]$Models,
    [switch]$InUse,
    [string]$Preview,
    [ValidateSet('', 'light', 'dark', 'contrast')][string]$Theme = '',
    [switch]$Hosted,
    [switch]$Events,
    [string]$SkipFile
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is many times slower while it draws a progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072  # TLS 1.2

. (Join-Path $PSScriptRoot 'common.ps1')
$App = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Runtime = Join-Path $App 'runtime'
$NewComfyDir = Join-Path $App 'ComfyUI'
$NoGpuText = 'No NVIDIA graphics card was found, or its driver is not installed. ComfyAvatar needs an NVIDIA card with 6 GB or more and its driver (https://www.nvidia.com/Download/index.aspx).'
$Catalog = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'models.json') | ConvertFrom-Json
$LogFile = Join-Path $Runtime 'install.log'
$ComfyAndTorchGB = 6.5   # what a new ComfyUI with PyTorch and its packages takes on disk

# -Packs stills,anime arrives from a .cmd as one string. A folder's name may hold a comma but never a "|".
if ($Packs) { $Packs = @($Packs | ForEach-Object { $_ -split '[,\s]+' } | Where-Object { $_ }) }
if ($Reuse) { $Reuse = @($Reuse | ForEach-Object { if ($_.Contains('|')) { $_ -split '\|' } else { $_ -split ',' } } | Where-Object { $_ }) }
if ($Events) {
    # The window reads this process's output: UTF-8, and each line as soon as it is written.
    [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
    $env:PYTHONUNBUFFERED = '1'
    $env:PYTHONUTF8 = '1'
}

# ---- small helpers -------------------------------------------------------------------------------

function Write-Log([string]$Text) {
    New-Item -ItemType Directory -Force $Runtime | Out-Null
    Add-Content -LiteralPath $LogFile -Value ("{0}  {1}" -f (Get-Date -Format 's'), $Text) -Encoding UTF8
}

function Send-Event([string]$Event, [hashtable]$Data = @{}) {
    # One line for the window to read; nothing without it.
    if (-not $Events) { return }
    $Data.event = $Event
    [Console]::Out.WriteLine('::event ' + ($Data | ConvertTo-Json -Compress -Depth 5))
}

function Write-Step([string]$Id, [string]$Text) {
    $script:StepNo++
    Send-Event 'step' @{ id = $Id; text = $Text }
    Write-Host ''
    Write-Host ("[{0}/{1}] {2}" -f $script:StepNo, $script:StepCount, $Text) -ForegroundColor Cyan
    Write-Log $Text
}

function Write-Note([string]$Text, [string]$Color = 'Gray') {
    Write-Host "  $Text" -ForegroundColor $Color
    Write-Log "  $Text"
    Send-Event 'note' @{ text = $Text; warn = ($Color -eq 'Yellow') }
}

function Invoke-Native {
    # Run a program, its output straight to this window; stop with $What if it fails.
    param([string]$Exe, [string[]]$Arguments, [string]$What)
    Write-Log ("run: {0} {1}" -f $Exe, ($Arguments -join ' '))
    $code = Start-Native $Exe $Arguments
    if ($code -ne 0) { throw "$What failed (exit code $code). The lines above say why." }
}

function Test-Native {
    # Whether a program runs and exits with 0, its output hidden.
    param([string]$Exe, [string[]]$Arguments)
    if (-not (Test-Path -LiteralPath $Exe)) { return $false }
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) }
    catch { return $false }
    finally { $ErrorActionPreference = $old }
}

function Get-File {
    # Every download is checked against the catalog's sha256; one without a checksum is refused.
    param([string]$Url, [string]$Dest, [string]$Sha256)
    if ($Sha256 -notmatch '^[0-9a-fA-F]{64}$') { throw "models.json gives no sha256 for $Url, so it is not downloaded." }
    if (-not $Url.StartsWith('https://')) { throw "models.json gives $Url, which is not an https address." }
    New-Item -ItemType Directory -Force (Split-Path $Dest) | Out-Null
    for ($try = 1; $try -le 4; $try++) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Dest -UserAgent 'ComfyAvatar-installer/1.0'
            break
        } catch {
            if ($try -eq 4) { throw "Could not download $Url ($($_.Exception.Message)). Check the internet connection." }
            Start-Sleep -Seconds (5 * $try)
        }
    }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Dest).Hash -ne $Sha256.ToUpper()) {
        Remove-Item -LiteralPath $Dest -Force
        throw "The download of $Url is damaged (wrong checksum). Run the installer again."
    }
}

# ---- this PC ---------------------------------------------------------------------------------------

function Get-Gpu {
    $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    if ($smi) { $smi = $smi.Source } else {
        $smi = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
        if (-not (Test-Path $smi)) { return $null }
    }
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $line = & $smi --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits 2>$null | Select-Object -First 1 }
    catch { $line = $null }
    finally { $ErrorActionPreference = $old }
    if (-not $line) { return $null }
    $p = $line -split ',\s*'
    [pscustomobject]@{ Name = $p[0].Trim(); VramGB = [int][math]::Round([double]$p[1] / 1024); Driver = [double]$p[2] }
}

function Get-FreeBytes([string]$Path) {
    ([IO.DriveInfo]([IO.Path]::GetPathRoot($Path))).AvailableFreeSpace
}

# ---- ComfyUI and the model files -----------------------------------------------------------------

function Resolve-Comfy([string]$Dir) {
    # A ComfyUI folder (one with main.py; a portable build's outer folder works too) and its Python.
    if (-not $Dir) { return $null }
    $Dir = $Dir.Trim().Trim('"').TrimEnd('\', '/')
    foreach ($d in @($Dir, (Join-Path $Dir 'ComfyUI'))) {
        if (Test-Path -LiteralPath (Join-Path $d 'main.py')) {
            $d = (Resolve-Path -LiteralPath $d).Path
            $py = $null
            foreach ($cand in @((Join-Path $d '.venv\Scripts\python.exe'), (Join-Path $d 'venv\Scripts\python.exe'),
                                (Join-Path (Split-Path $d) 'python_embeded\python.exe'))) {
                if (Test-Path -LiteralPath $cand) { $py = $cand; break }
            }
            return [pscustomobject]@{ Dir = $d; Python = $py }
        }
    }
    return $null
}

function Get-ConfiguredComfy {
    # The ComfyUI that config.json, with config.local.json over it, names; $null if it is not there.
    $dir = $null
    foreach ($name in @('config.json', 'config.local.json')) {
        $path = Join-Path $App $name
        if (Test-Path -LiteralPath $path) {
            try { $c = Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json; if ($c.comfy_dir) { $dir = $c.comfy_dir } } catch { }
        }
    }
    Resolve-Comfy $dir
}

function Get-ModelPath([string]$Id, [string]$Comfy) {
    $f = $Catalog.files.$Id
    if ($f.dir.StartsWith('@')) { return Join-Path (Join-Path $App $f.dir.Substring(1)) $f.name }
    Join-Path (Join-Path $Comfy $f.dir) $f.name
}

function Test-Model([string]$Id, [string]$Comfy) {
    $path = Get-ModelPath $Id $Comfy
    (Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path).Length -eq [int64]$Catalog.files.$Id.size)
}

function Get-PackState([string]$Comfy) {
    # id -> bytes still to download (0 = installed)
    $state = @{}
    foreach ($pack in $Catalog.packs) {
        $missing = [int64]0
        foreach ($id in $pack.files) { if (-not (Test-Model $id $Comfy)) { $missing += [int64]$Catalog.files.$id.size } }
        $state[$pack.id] = $missing
    }
    $state
}

function Test-Installed($Comfy) {
    # Whether pictures can be made: a ComfyUI with its Python, and the files of one of the picture models.
    if (-not $Comfy -or -not $Comfy.Python) { return $false }
    $state = Get-PackState $Comfy.Dir
    @('stills', 'moss' | Where-Object { $state[$_] -eq 0 }).Count -gt 0
}

function Get-DriverProblem($Gpu) {
    # What is wrong with this NVIDIA driver for the PyTorch setup installs, or nothing. The rule of install.py's torch_index.
    foreach ($entry in $Catalog.torch.indexes) {
        if ($Gpu.Driver -ge $entry.min_driver -and -not @($entry.not_for | Where-Object { $_ -and $Gpu.Name -like "*$_*" }).Count) { return }
    }
    "The driver of your graphics card is too old ($($Gpu.Driver)). Get the new one from NVIDIA, restart the PC and open setup again."
}

function Get-FolderProblem([string]$Dir) {
    # Why this folder is a bad home for ComfyAvatar: @{ Kind = 'bad' (setup cannot work here) or 'warn'; Text = ... }, or nothing.
    $inside = { param($Parent) $Parent -and ("$Dir\").StartsWith($Parent.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) }
    $move = 'Close this window, move the folder to a place like C:\ComfyAvatar, and start setup there.'
    if (& $inside ([IO.Path]::GetTempPath())) { return @{ Kind = 'bad'; Text = "This is a temporary folder, which Windows empties. $move If it came as a ZIP, extract all of it there." } }
    try { New-Item -ItemType Directory -Force $Runtime | Out-Null; $probe = Join-Path $Runtime "try-$PID"; [IO.File]::Create($probe, 1, 'DeleteOnClose').Dispose() }
    catch { return @{ Kind = 'bad'; Text = "Windows does not let setup write in this folder. $move" } }
    foreach ($name in @('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial')) {
        if (& $inside ([Environment]::GetEnvironmentVariable($name))) { return @{ Kind = 'warn'; Text = "This folder is in OneDrive, which would upload every model to the cloud. $move" } }
    }
    if ($Dir.Length -gt 110) { return @{ Kind = 'warn'; Text = "This folder's path is long ($($Dir.Length) characters), and Windows may refuse some files. $move" } }
}

function Get-DownloadBytes([string[]]$PackIds, [string]$Comfy, $Have = @{}) {
    # What these packs still download. $Have: file id -> a copy of the file on this PC, which is used instead.
    $seen = @{}
    $total = [int64]0
    foreach ($pack in $Catalog.packs) {
        if ($PackIds -notcontains $pack.id) { continue }
        foreach ($id in $pack.files) {
            if ($seen[$id]) { continue }
            $seen[$id] = $true
            if (-not $Have[$id] -and -not (Test-Model $id $Comfy)) { $total += [int64]$Catalog.files.$id.size }
        }
    }
    $total
}

function Get-DriveNeeds([string[]]$PackIds, [string]$Comfy, [bool]$New, $Have = @{}) {
    # drive -> the bytes setup writes there. A copy on the same drive is linked, so it takes no space.
    $needs = @{}
    if ($New -and -not (Test-Path -LiteralPath (Join-Path $Comfy '.venv\Scripts\python.exe'))) { $needs[[IO.Path]::GetPathRoot($Comfy).ToUpper()] = $ComfyAndTorchGB * $GB }
    foreach ($id in @($Catalog.packs | Where-Object { $PackIds -contains $_.id } | ForEach-Object { $_.files } | Select-Object -Unique)) {
        if (Test-Model $id $Comfy) { continue }
        $drive = [IO.Path]::GetPathRoot((Get-ModelPath $id $Comfy)).ToUpper()
        if ($Have[$id] -and [IO.Path]::GetPathRoot($Have[$id]).ToUpper() -eq $drive) { continue }
        $needs[$drive] = [double]$needs[$drive] + [int64]$Catalog.files.$id.size
    }
    $needs
}

function Get-SpaceProblem($Needs) {
    # What to tell the user when a drive has too little room (5 GB stay free), or nothing.
    foreach ($drive in $Needs.Keys) {
        $need = $Needs[$drive] / $GB + 5
        $free = (Get-FreeBytes $drive) / $GB
        if ($need -gt $free) { return ('This needs {0:N0} GB on {1} and {2:N0} GB are free. Free some space or choose fewer models.' -f $need, $drive.TrimEnd('\'), $free) }
    }
}

function Get-PackWarning($Pack, $Gpu, [int]$RamGB) {
    $why = @()
    if (-not $Gpu) { return $null }
    if ($Pack.min_vram_gb -and $Gpu.VramGB -lt $Pack.min_vram_gb) { $why += "a graphics card with $($Pack.min_vram_gb) GB (this PC: $($Gpu.VramGB) GB)" }
    if ($Pack.min_ram_gb -and $RamGB -lt $Pack.min_ram_gb) { $why += "$($Pack.min_ram_gb) GB of memory (this PC: $RamGB GB)" }
    if ($why) { return 'Wants ' + ($why -join ' and ') + ', so it may not run here.' }
    $null
}

function Test-DefaultPack($Pack, $Gpu, [int]$RamGB) {
    # Ticked from the start: the packs marked so, and those meant for a card as large as this one.
    $Pack.default -or ($Pack.default_vram_gb -and $Gpu -and $Gpu.VramGB -ge $Pack.default_vram_gb -and -not (Get-PackWarning $Pack $Gpu $RamGB))
}

function Get-ReuseFolders($Found, [string[]]$PackIds, [string]$Comfy) {
    # The folders among the models found on this PC that hold a file these packs still need.
    $need = @($Catalog.packs | Where-Object { $PackIds -contains $_.id } | ForEach-Object { $_.files } | Select-Object -Unique |
        Where-Object { -not (Test-Model $_ $Comfy) })
    @($Found | Where-Object { $_.Kind -eq 'pack' -and $need -contains $_.Id } | ForEach-Object { $_.Folder } | Select-Object -Unique)
}

# ---- the install steps ---------------------------------------------------------------------------

function Install-Uv {
    $uv = Join-Path $Runtime 'uv\uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) {
        $zip = Join-Path $Runtime "downloads\uv-$($Catalog.uv.version).zip"
        Get-File $Catalog.uv.zip $zip $Catalog.uv.sha256
        New-Item -ItemType Directory -Force (Join-Path $Runtime 'uv') | Out-Null
        Invoke-Native "$env:SystemRoot\System32\tar.exe" @('-xf', $zip, '-C', (Join-Path $Runtime 'uv')) 'Unpacking uv'
        if (-not (Test-Path -LiteralPath $uv)) {
            $found = Get-ChildItem -LiteralPath (Join-Path $Runtime 'uv') -Recurse -Filter uv.exe | Select-Object -First 1
            if (-not $found) { throw 'uv.exe was not in the uv download.' }
            $uv = $found.FullName
        }
    }
    # uv keeps its Python and its download cache in runtime\, not in the user's profile.
    $env:UV_CACHE_DIR = Join-Path $Runtime 'cache'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime 'python'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    $env:UV_HTTP_TIMEOUT = '300'
    $uv
}

function Install-ComfyUI([string]$Uv, $Gpu) {
    $marker = Join-Path $NewComfyDir '.comfyavatar-version'
    if (-not ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $Catalog.comfyui.version))) {
        Write-Note "Getting ComfyUI $($Catalog.comfyui.version)"
        $zip = Join-Path $Runtime "downloads\ComfyUI-$($Catalog.comfyui.version).zip"
        Get-File $Catalog.comfyui.zip $zip $Catalog.comfyui.sha256
        New-Item -ItemType Directory -Force $NewComfyDir | Out-Null
        Invoke-Native "$env:SystemRoot\System32\tar.exe" @('-xf', $zip, '-C', $NewComfyDir, '--strip-components', '1') 'Unpacking ComfyUI'
        Set-Content -LiteralPath $marker -Value $Catalog.comfyui.version -Encoding ASCII
    } else {
        Write-Note "ComfyUI $($Catalog.comfyui.version) is there"
    }
    $py = Join-Path $NewComfyDir '.venv\Scripts\python.exe'
    if (-not (Test-Native $py @('-c', 'import sys'))) {
        Write-Note "Getting Python $($Catalog.python)"
        Invoke-Native $Uv @('python', 'install', $Catalog.python) 'Installing Python'
        Invoke-Native $Uv @('venv', '--clear', '--python', $Catalog.python, (Join-Path $NewComfyDir '.venv')) 'Making the Python environment'
    }
    if (-not (Test-Native $py @('-c', 'import torch'))) {
        $old = Get-Location
        Set-Location $App
        try { $index = & $py -m comfyavatar.install torch-index --driver $Gpu.Driver --gpu $Gpu.Name } finally { Set-Location $old }
        if ($LASTEXITCODE -ne 0 -or -not $index) {
            throw "The NVIDIA driver ($($Gpu.Driver)) is too old for PyTorch. Update it (https://www.nvidia.com/Download/index.aspx), restart the PC and run the installer again."
        }
        Write-Note "Getting PyTorch for this graphics card ($($index.Split('/')[-1]), about 3 GB)"
        Invoke-Native $Uv (@('pip', 'install', '--python', $py) + @($Catalog.torch.packages) + @('--index-url', $index)) 'Installing PyTorch'
    }
    Write-Note "Getting ComfyUI's packages"
    Invoke-Native $Uv (@('pip', 'install', '--python', $py, '-r', (Join-Path $NewComfyDir 'requirements.txt')) + @($Catalog.extra_packages)) "Installing ComfyUI's packages"
    if (-not (Test-Native $py @('-c', 'import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)'))) {
        Write-Note 'PyTorch does not see the graphics card. Update the NVIDIA driver, restart and run the installer again.' 'Yellow'
    }
    $py
}

function Install-Extras([string]$Uv, [string]$Py) {
    # A ComfyUI the user already had: add only what ComfyAvatar needs on top (the tagger's onnxruntime).
    foreach ($pkg in $Catalog.extra_packages) {
        if (-not (Test-Native $Py @('-c', "import $pkg"))) {
            Invoke-Native $Uv @('pip', 'install', '--python', $Py, $pkg) "Installing $pkg"
        }
    }
}

function New-Shortcut {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $lnk = Join-Path $desktop 'ComfyAvatar.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = Join-Path $App 'ComfyAvatar.cmd'
    $s.WorkingDirectory = $App
    $s.IconLocation = Join-Path $PSScriptRoot 'comfyavatar.ico'
    $s.Description = 'ComfyAvatar: pictures, video and LoRA training through ComfyUI'
    $s.Save()
    $lnk
}

# ---- main ------------------------------------------------------------------------------------------

$script:StepNo = 0
$script:StepCount = 0
$lock = $null
try {
    Set-Location $App
    $windowed = -not ($Yes -or $ListModels)
    if ($windowed -and -not $Hosted -and -not $Preview) {
        # The window does not need this console: go on in a hidden one and let this one close.
        $again = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-STA', '-File', $PSCommandPath, '-Hosted')
        if ($Packs) { $again += @('-Packs', ($Packs -join ',')) }
        if ($ComfyDir) { $again += @('-ComfyDir', $ComfyDir) }
        if ($Reuse) { $again += @('-Reuse', (($Reuse -join '|') + '|')) }
        if ($Theme) { $again += @('-Theme', $Theme) }
        foreach ($name in @('NewComfy', 'NoShortcut', 'Guide', 'Models', 'InUse')) { if (Get-Variable $name -ValueOnly) { $again += "-$name" } }
        Write-Host 'Opening ComfyAvatar setup...'
        $ready = New-Object Threading.EventWaitHandle($false, 'ManualReset', 'Local\ComfyAvatar-window-ready')
        $window = Start-Process -FilePath $PowerShellExe -ArgumentList (($again | ForEach-Object { Format-Arg $_ }) -join ' ') -WorkingDirectory $App -WindowStyle Hidden -PassThru
        for ($i = 0; $i -lt 100 -and -not $window.HasExited -and -not $ready.WaitOne(200); $i++) { }   # this console stays until there is something to see
        exit 0
    }

    $gpu = Get-Gpu
    $ramGB = [int][math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / $GB)

    # What setup starts with: a ComfyUI named on the command line or in the config, else a new one.
    $configured = Get-ConfiguredComfy
    $mode = 'new'
    $existing = ''
    if ($NewComfy) {
        if ($configured -and $configured.Dir -ne $NewComfyDir) { $existing = $configured.Dir }
    } elseif ($ComfyDir) {
        $mode = 'existing'; $existing = $ComfyDir
    } elseif ($configured -and $configured.Dir -ne $NewComfyDir) {
        $mode = 'existing'; $existing = $configured.Dir
    }

    if ($windowed) {
        . (Join-Path $PSScriptRoot 'window.ps1')
        . (Join-Path $PSScriptRoot 'guide.ps1')
        # A first visit starts at the guide; someone who has ComfyAvatar and opens setup again wants to change something.
        $page = if ($Models) { 'models' } elseif ($InUse) { 'use' } elseif ($Guide) { 'guide' } elseif ($Packs -or $ComfyDir -or $NewComfy -or (Test-Installed $configured)) { 'choose' } else { 'guide' }
        $start = @{ Gpu = $gpu; RamGB = $ramGB; Mode = $mode; ExistingDir = $existing; Packs = $Packs; Reuse = @($Reuse)
                    NoShortcut = [bool]$NoShortcut; Page = $page; Theme = $Theme; Preview = $Preview }
        exit (Show-Setup $start)
    }
    if ($ListModels) {
        Write-Models @(Find-Models $Catalog $App (Get-ModelFolders @($existing, $NewComfyDir)))
        Write-Host ''
        Write-Host $UninstallHelp
        exit 0
    }

    $Host.UI.RawUI.WindowTitle = 'ComfyAvatar setup'
    Write-Host 'ComfyAvatar setup' -ForegroundColor White
    Write-Log "setup started in $App"
    $lock = New-Object Threading.Mutex($false, 'Local\ComfyAvatar-setup')
    $mine = $true
    try { $mine = $lock.WaitOne(0) } catch [Threading.AbandonedMutexException] { }   # the last run was stopped: the lock is ours
    if (-not $mine) { $lock = $null; throw 'Another ComfyAvatar setup is running. Wait until it is done, or close it.' }
    if ($App.Length -gt 110) {
        Write-Note "This folder's path is long ($($App.Length) characters). If the install fails, move the folder closer to the drive (for example C:\ComfyAvatar) and run it again." 'Yellow'
    }
    if (-not $gpu) { throw $NoGpuText }

    $startComfy = if ($mode -eq 'existing') { (Resolve-Comfy $existing).Dir } else { $NewComfyDir }
    if ($Packs) { $selected = @($Packs | Where-Object { $_ -ne 'none' }) } else {
        $selected = @($Catalog.packs | Where-Object { Test-DefaultPack $_ $gpu $ramGB } | ForEach-Object { $_.id })
    }
    if ($startComfy) {
        $state = Get-PackState $startComfy
        $selected = @(@($selected) + @($Catalog.packs | Where-Object { $state[$_.id] -eq 0 } | ForEach-Object { $_.id }) | Select-Object -Unique)
    }
    foreach ($p in $selected) {
        if (-not ($Catalog.packs | Where-Object { $_.id -eq $p })) {
            throw "There is no model pack '$p'. The packs are: $(($Catalog.packs | ForEach-Object { $_.id }) -join ', ')."
        }
    }

    $comfy = $null
    $py = $null
    if ($mode -eq 'existing') {
        $found = Resolve-Comfy $existing
        if (-not $found) { throw "No ComfyUI (main.py) in $existing." }
        if (-not $found.Python) { throw "No Python found beside the ComfyUI in $($found.Dir) (looked for .venv, venv and python_embeded)." }
        $comfy = $found.Dir
        $py = $found.Python
    }
    $packList = @($selected)
    $goal = if ($comfy) { $comfy } else { $NewComfyDir }
    $reuseList = @($Reuse | Where-Object { $_ })
    if (-not $Events) {   # the window has looked already, and asked
        foreach ($folder in (Get-ReuseFolders @(Find-Models $Catalog $App (Get-ModelFolders @($existing, $NewComfyDir))) $packList $goal)) {
            if ($reuseList -notcontains $folder) { Write-Note "Model files found in ${folder}: used instead of downloaded."; $reuseList += $folder }
        }
    }
    $script:StepCount = 4 + $(if ($NoShortcut) { 0 } else { 1 })
    $have = @{}
    if ($reuseList) { foreach ($m in (Find-Models $Catalog $App $reuseList)) { if ($m.Kind -eq 'pack') { $have[$m.Id] = $m.Path } } }
    $problem = Get-SpaceProblem (Get-DriveNeeds $packList $goal (-not $comfy) $have)
    if ($problem) { throw $problem }

    Write-Step 'tools' 'Getting the installer tool (uv)'
    $uv = Install-Uv

    if ($comfy) {
        Write-Step 'comfy' "Checking the ComfyUI in $comfy"
        Install-Extras $uv $py
    } else {
        Write-Step 'comfy' 'Installing ComfyUI, Python and PyTorch (the first time this takes a while)'
        $comfy = $NewComfyDir
        $py = Install-ComfyUI $uv $gpu
    }

    # The settings already now: whoever closes setup during the downloads can use what has arrived.
    Invoke-Native $py @('-m', 'comfyavatar.install', 'config', '--comfy-dir', $comfy, '--python', $py) 'Writing the settings'

    Write-Step 'models' $(if ($packList) { "Getting the models: $($packList -join ', ')" } else { 'No model packs chosen' })
    if ($packList) {
        $more = @()
        foreach ($r in $reuseList) { $more += @('--reuse', $r) }
        if ($Events) {
            # The window can show a page to sign in on and has a button to skip it.
            $more += @('--browser', '--events')
            if ($SkipFile) { $more += @('--skip-file', $SkipFile) }
        }
        Invoke-Native $py (@('-m', 'comfyavatar.install', 'get') + $packList + @('--comfy-dir', $comfy) + $more) 'Getting the models'
    }

    Write-Step 'settings' 'Writing the settings (config.local.json)'
    Invoke-Native $py @('-m', 'comfyavatar.install', 'config', '--comfy-dir', $comfy, '--python', $py) 'Writing the settings'

    if (-not $NoShortcut) {
        Write-Step 'shortcut' 'Putting a ComfyAvatar shortcut on the desktop'
        Write-Note (New-Shortcut)
    }

    Write-Host ''
    Invoke-Native $py @('-m', 'comfyavatar.install', 'status', '--comfy-dir', $comfy) 'Listing the packs'
    Write-Host ''
    Write-Host 'ComfyAvatar is installed.' -ForegroundColor Green
    Write-Host 'Start it with the ComfyAvatar shortcut on the desktop (or ComfyAvatar.cmd in this folder): the window shows what to do next.'
    Write-Host 'Run "Install ComfyAvatar" again at any time to add model packs.'
    Write-Log 'setup finished'
    Send-Event 'finished' @{ comfy = $comfy }
    exit 0
}
catch {
    $why = $_.Exception.Message
    Write-Log "STOPPED: $why"
    Write-Log ($_.ScriptStackTrace)
    Send-Event 'failed' @{ text = $why }
    if ($windowed -and -not $Preview) {
        # The window could not open: say so where the user can see it.
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show("Setup stopped: $why`n`nDetails are in $LogFile", 'ComfyAvatar setup', 'OK', 'Error')
        exit 1
    }
    Write-Host ''
    Write-Host "Setup stopped: $why" -ForegroundColor Red
    Write-Host 'Nothing is lost: run Install ComfyAvatar again and it goes on from where it stopped.'
    Write-Host "Details are in $LogFile"
    exit 1
}
finally {
    if ($lock) { try { $lock.ReleaseMutex() } catch { } }
}

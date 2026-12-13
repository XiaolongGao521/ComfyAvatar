<#
ComfyAvatar setup. Double-click "Install ComfyAvatar.cmd" (in the folder above this one) to run it.

It shows one window: where ComfyUI goes and which model packs to download. Then, without further
questions, it gets uv and Python, ComfyUI, the PyTorch build that suits the NVIDIA driver, ComfyUI's
packages and the chosen models, writes config.local.json and puts a ComfyAvatar shortcut on the desktop.
Everything lands in this folder (runtime\ and ComfyUI\), so deleting the folder removes it all.
Run it again at any time: what is there is kept, an interrupted download goes on where it stopped,
and the window offers the packs not installed yet.

Without the window (all optional):
  -Packs stills,anime     the packs to install
  -ComfyDir D:\ComfyUI    use this ComfyUI (a folder with main.py) instead of installing one
  -Reuse D:\old\models    a folder with model files already on this PC: they are linked or copied, not downloaded
  -Yes                    no window and no questions
  -NoShortcut             no desktop shortcut
  -PreviewPicker x.png    draw the window into a picture and stop (for testing)
#>
[CmdletBinding()]
param(
    [string[]]$Packs,
    [string]$ComfyDir,
    [string[]]$Reuse,
    [switch]$Yes,
    [switch]$NoShortcut,
    [string]$PreviewPicker
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is many times slower while it draws a progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072  # TLS 1.2

. (Join-Path $PSScriptRoot 'common.ps1')
$App = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Runtime = Join-Path $App 'runtime'
$NewComfy = Join-Path $App 'ComfyUI'
$Catalog = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'models.json') | ConvertFrom-Json
$LogFile = Join-Path $Runtime 'install.log'
$GB = [double](1024 * 1024 * 1024)
$ComfyAndTorchGB = 6.5   # what a new ComfyUI with PyTorch and its packages takes on disk

# -Packs stills,anime arrives from a .cmd as one string
if ($Packs) { $Packs = @($Packs | ForEach-Object { $_ -split '[,\s]+' } | Where-Object { $_ }) }
if ($Reuse) { $Reuse = @($Reuse | ForEach-Object { $_ -split ',' } | Where-Object { $_ }) }

# ---- small helpers -------------------------------------------------------------------------------

function Write-Log([string]$Text) {
    New-Item -ItemType Directory -Force $Runtime | Out-Null
    Add-Content -LiteralPath $LogFile -Value ("{0}  {1}" -f (Get-Date -Format 's'), $Text) -Encoding UTF8
}

function Write-Step([string]$Text) {
    $script:StepNo++
    Write-Host ''
    Write-Host ("[{0}/{1}] {2}" -f $script:StepNo, $script:StepCount, $Text) -ForegroundColor Cyan
    Write-Log $Text
}

function Write-Note([string]$Text, [string]$Color = 'Gray') {
    Write-Host "  $Text" -ForegroundColor $Color
    Write-Log "  $Text"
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

function Format-GB([double]$Bytes) {
    if ($Bytes -gt 0 -and $Bytes -lt 0.1 * $GB) { return '{0:N0} MB' -f ($Bytes / 1MB) }   # the figure sliders: 46 MB, not 0.0 GB
    '{0:N1} GB' -f ($Bytes / $GB)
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

function Get-DownloadBytes([string[]]$PackIds, [string]$Comfy) {
    $seen = @{}
    $total = [int64]0
    foreach ($pack in $Catalog.packs) {
        if ($PackIds -notcontains $pack.id) { continue }
        foreach ($id in $pack.files) {
            if ($seen[$id]) { continue }
            $seen[$id] = $true
            if (-not (Test-Model $id $Comfy)) { $total += [int64]$Catalog.files.$id.size }
        }
    }
    $total
}

function Get-PackWarning($Pack, $Gpu, [int]$RamGB) {
    $why = @()
    if ($Pack.min_vram_gb -and $Gpu.VramGB -lt $Pack.min_vram_gb) { $why += "a graphics card with $($Pack.min_vram_gb) GB (this PC: $($Gpu.VramGB) GB)" }
    if ($Pack.min_ram_gb -and $RamGB -lt $Pack.min_ram_gb) { $why += "$($Pack.min_ram_gb) GB of memory (this PC: $RamGB GB)" }
    if ($why) { return 'Wants ' + ($why -join ' and ') + ': it may not run here.' }
    $null
}

# ---- the window --------------------------------------------------------------------------------

function Show-Picker {
    param($Gpu, [int]$RamGB, [string]$Mode, [string]$ExistingDir, [string[]]$Selected, [string]$PreviewPath)
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    if (-not ('ComfyAvatarDpi' -as [type])) {
        Add-Type -Name ComfyAvatarDpi -Namespace '' -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
    }
    [void][ComfyAvatarDpi]::SetProcessDPIAware()
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $g = [System.Drawing.Graphics]::FromHwnd([IntPtr]::Zero)
    $k = $g.DpiX / 96.0
    $g.Dispose()
    $W = [int](600 * $k)
    $grey = [System.Drawing.Color]::FromArgb(90, 90, 90)
    $warnColor = [System.Drawing.Color]::FromArgb(170, 60, 0)

    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'ComfyAvatar setup'
    $form.Font = New-Object System.Drawing.Font('Segoe UI', 10)
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.AutoSize = $true
    $form.AutoSizeMode = 'GrowAndShrink'
    $form.StartPosition = 'CenterScreen'
    $form.BackColor = [System.Drawing.Color]::White
    $form.Padding = New-Object System.Windows.Forms.Padding([int](20 * $k))

    function New-Stack {
        $p = New-Object System.Windows.Forms.FlowLayoutPanel
        $p.FlowDirection = 'TopDown'
        $p.WrapContents = $false
        $p.AutoSize = $true
        $p.AutoSizeMode = 'GrowAndShrink'
        $p.Margin = New-Object System.Windows.Forms.Padding(0)
        $p
    }
    # header, then the choices in a panel that scrolls on a small screen, then the total and the buttons
    $outer = New-Stack
    $form.Controls.Add($outer)
    $scroll = New-Object System.Windows.Forms.Panel
    $scroll.AutoScroll = $true
    $scroll.Margin = New-Object System.Windows.Forms.Padding(0)
    $flow = New-Stack
    $scroll.Controls.Add($flow)

    function New-Label([string]$Text, [int]$Size = 10, [string]$Style = 'Regular', $Color = $null, [int]$Indent = 0, [int]$Top = 0) {
        $l = New-Object System.Windows.Forms.Label
        $l.Text = $Text
        $l.AutoSize = $true
        $l.MaximumSize = New-Object System.Drawing.Size(($W - $Indent), 0)
        $l.Font = New-Object System.Drawing.Font('Segoe UI', $Size, [System.Drawing.FontStyle]$Style)
        if ($Color) { $l.ForeColor = $Color }
        $l.Margin = New-Object System.Windows.Forms.Padding($Indent, $Top, 0, [int](2 * $k))
        $l
    }
    function New-Row {
        $r = New-Object System.Windows.Forms.FlowLayoutPanel
        $r.FlowDirection = 'LeftToRight'
        $r.WrapContents = $false
        $r.AutoSize = $true
        $r.AutoSizeMode = 'GrowAndShrink'
        $r.Margin = New-Object System.Windows.Forms.Padding([int](22 * $k), 0, 0, 0)
        $r
    }
    function New-PathBox([string]$Text) {
        $t = New-Object System.Windows.Forms.TextBox
        $t.Text = $Text
        $t.Width = [int](430 * $k)
        $t
    }

    $outer.Controls.Add((New-Label 'ComfyAvatar setup' 16 'Bold'))
    $outer.Controls.Add((New-Label ("This PC: {0}, {1} GB  -  {2} GB memory  -  {3} free on {4}" -f $Gpu.Name, $Gpu.VramGB, $RamGB,
        (Format-GB (Get-FreeBytes $App)), ([IO.Path]::GetPathRoot($App).TrimEnd('\'))) 9 'Regular' $grey))

    $outer.Controls.Add($scroll)

    # where ComfyUI is
    $flow.Controls.Add((New-Label 'ComfyUI' 11 'Bold' $null 0 ([int](10 * $k))))
    $rbNew = New-Object System.Windows.Forms.RadioButton
    $rbNew.Text = "Install ComfyUI in this folder (about $ComfyAndTorchGB GB with PyTorch)"
    $rbNew.AutoSize = $true
    $rbOld = New-Object System.Windows.Forms.RadioButton
    $rbOld.Text = 'Use a ComfyUI I already have:'
    $rbOld.AutoSize = $true
    $flow.Controls.Add($rbNew)
    $flow.Controls.Add($rbOld)
    $rowOld = New-Row
    $tbOld = New-PathBox $ExistingDir
    $btOld = New-Object System.Windows.Forms.Button
    $btOld.Text = 'Browse...'
    $btOld.AutoSize = $true
    $rowOld.Controls.Add($tbOld)
    $rowOld.Controls.Add($btOld)
    $flow.Controls.Add($rowOld)
    $lbOld = New-Label '' 9 'Regular' $warnColor ([int](22 * $k))
    $flow.Controls.Add($lbOld)

    # the packs
    $flow.Controls.Add((New-Label 'Models to download' 11 'Bold' $null 0 ([int](10 * $k))))
    $boxes = @{}
    foreach ($pack in $Catalog.packs) {
        $cb = New-Object System.Windows.Forms.CheckBox
        $cb.Text = $pack.title
        $cb.AutoSize = $true
        $cb.Font = New-Object System.Drawing.Font('Segoe UI', 10, [System.Drawing.FontStyle]::Bold)
        $cb.Margin = New-Object System.Windows.Forms.Padding(0, [int](6 * $k), 0, 0)
        $cb.Checked = $Selected -contains $pack.id
        $boxes[$pack.id] = $cb
        $flow.Controls.Add($cb)
        $flow.Controls.Add((New-Label $pack.text 9 'Regular' $grey ([int](22 * $k))))
        $warn = Get-PackWarning $pack $Gpu $RamGB
        if ($warn) { $flow.Controls.Add((New-Label $warn 9 'Regular' $warnColor ([int](22 * $k)))) }
    }

    # files already on this PC
    $flow.Controls.Add((New-Label 'Model files already downloaded? (optional)' 11 'Bold' $null 0 ([int](12 * $k))))
    $flow.Controls.Add((New-Label 'The folder that holds them, for example an older ComfyUI''s models folder: they are used instead of downloaded.' 9 'Regular' $grey))
    $rowReuse = New-Row
    $rowReuse.Margin = New-Object System.Windows.Forms.Padding(0)
    $tbReuse = New-PathBox ''
    $tbReuse.Width = [int](452 * $k)
    $btReuse = New-Object System.Windows.Forms.Button
    $btReuse.Text = 'Browse...'
    $btReuse.AutoSize = $true
    $rowReuse.Controls.Add($tbReuse)
    $rowReuse.Controls.Add($btReuse)
    $flow.Controls.Add($rowReuse)

    # totals and buttons
    $lbTotal = New-Label '' 10 'Bold' $null 0 ([int](12 * $k))
    $outer.Controls.Add($lbTotal)
    $rowButtons = New-Object System.Windows.Forms.FlowLayoutPanel
    $rowButtons.AutoSize = $true
    $rowButtons.Margin = New-Object System.Windows.Forms.Padding(0, [int](10 * $k), 0, 0)
    $btGo = New-Object System.Windows.Forms.Button
    $btGo.Text = 'Install'
    $btGo.AutoSize = $true
    $btGo.MinimumSize = New-Object System.Drawing.Size([int](110 * $k), [int](34 * $k))
    $btCancel = New-Object System.Windows.Forms.Button
    $btCancel.Text = 'Cancel'
    $btCancel.AutoSize = $true
    $btCancel.MinimumSize = New-Object System.Drawing.Size([int](110 * $k), [int](34 * $k))
    $btCancel.DialogResult = 'Cancel'
    $rowButtons.Controls.Add($btGo)
    $rowButtons.Controls.Add($btCancel)
    $outer.Controls.Add($rowButtons)
    $form.AcceptButton = $btGo
    $form.CancelButton = $btCancel

    $ui = @{ Result = $null }
    $refresh = {
        $old = $rbOld.Checked
        $tbOld.Enabled = $old
        $btOld.Enabled = $old
        $comfy = $NewComfy
        $lbOld.Text = ''
        $lbOld.Visible = $false
        if ($old) {
            $found = Resolve-Comfy $tbOld.Text
            if ($found) {
                $comfy = $found.Dir
                if (-not $found.Python) { $lbOld.Text = 'No Python found beside this ComfyUI (.venv, venv or python_embeded).' }
            } else {
                $comfy = $null
                $lbOld.Text = 'Pick the folder that holds ComfyUI''s main.py.'
            }
        }
        $chosen = @()
        $state = if ($comfy) { Get-PackState $comfy } else { @{} }
        foreach ($pack in $Catalog.packs) {
            $cb = $boxes[$pack.id]
            $missing = if ($comfy) { $state[$pack.id] } else { [int64]1 }
            $all = [int64]0
            foreach ($id in $pack.files) { $all += [int64]$Catalog.files.$id.size }
            if ($comfy -and $missing -eq 0) {
                $cb.Checked = $true
                $cb.Enabled = $false
                $cb.Text = "$($pack.title)  (installed)"
            } else {
                $cb.Enabled = $true
                $cb.Text = "$($pack.title)  ($(Format-GB $(if ($comfy) { $missing } else { $all })))"
            }
            if ($cb.Checked -and $cb.Enabled) { $chosen += $pack.id }
        }
        $bytes = if ($comfy) { Get-DownloadBytes $chosen $comfy } else { [int64]0 }
        $need = $bytes / $GB + $(if ($old) { 0 } else { $ComfyAndTorchGB })
        $free = (Get-FreeBytes $App) / $GB
        $extra = if ($old) { '' } else { " plus about $ComfyAndTorchGB GB for ComfyUI and PyTorch" }
        $lbTotal.Text = ('To download: {0}{1}.  Free on this drive: {2:N1} GB.' -f (Format-GB $bytes), $extra, $free)
        if ($need + 5 -gt $free) {
            $lbTotal.ForeColor = $warnColor
            $lbTotal.Text += '  Not enough space: untick a pack or free some space.'
        } else {
            $lbTotal.ForeColor = [System.Drawing.Color]::Black
        }
        $lbOld.Visible = [bool]$lbOld.Text
        $btGo.Enabled = (-not $old -or ($comfy -and $found.Python)) -and ($need + 5 -le $free)
        $ui.Comfy = $comfy
        $ui.Chosen = $chosen
    }
    $rbNew.add_CheckedChanged($refresh)
    $tbOld.add_TextChanged($refresh)
    foreach ($cb in $boxes.Values) { $cb.add_CheckedChanged($refresh) }
    $pickFolder = {
        param($box, $text)
        $d = New-Object System.Windows.Forms.FolderBrowserDialog
        $d.Description = $text
        if ($box.Text -and (Test-Path -LiteralPath $box.Text)) { $d.SelectedPath = $box.Text }
        if ($d.ShowDialog($form) -eq 'OK') { $box.Text = $d.SelectedPath }
    }
    $btOld.add_Click({ & $pickFolder $tbOld 'The ComfyUI folder (the one with main.py)' })
    $btReuse.add_Click({ & $pickFolder $tbReuse 'A folder with model files already on this PC' })
    $btGo.add_Click({
        $ui.Result = [pscustomobject]@{
            Mode = $(if ($rbOld.Checked) { 'existing' } else { 'new' })
            ComfyDir = $ui.Comfy
            Packs = @($ui.Chosen)
            Reuse = $(if ($tbReuse.Text.Trim()) { @($tbReuse.Text.Trim()) } else { @() })
        }
        $form.DialogResult = 'OK'
        $form.Close()
    })

    if ($Mode -eq 'existing') { $rbOld.Checked = $true } else { $rbNew.Checked = $true }
    & $refresh
    # The middle part as tall as it needs, but no taller than the screen leaves room for.
    $flow.PerformLayout()
    $pref = $flow.PreferredSize
    $room = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea.Height - [int](260 * $k)
    $bar = [System.Windows.Forms.SystemInformation]::VerticalScrollBarWidth
    if ($pref.Height -le $room) { $scroll.Size = New-Object System.Drawing.Size($pref.Width, $pref.Height) }
    else { $scroll.Size = New-Object System.Drawing.Size(($pref.Width + $bar + [int](4 * $k)), [Math]::Max($room, [int](200 * $k))) }

    if ($PreviewPath) {
        $form.StartPosition = 'Manual'
        $form.Location = New-Object System.Drawing.Point(-5000, -5000)
        $form.Show()
        [System.Windows.Forms.Application]::DoEvents()
        $bmp = New-Object System.Drawing.Bitmap($form.Width, $form.Height)
        $form.DrawToBitmap($bmp, (New-Object System.Drawing.Rectangle(0, 0, $form.Width, $form.Height)))
        $bmp.Save($PreviewPath, [System.Drawing.Imaging.ImageFormat]::Png)
        $form.Close()
        return $null
    }
    [void]$form.ShowDialog()
    $ui.Result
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
    $marker = Join-Path $NewComfy '.comfyavatar-version'
    if (-not ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $Catalog.comfyui.version))) {
        Write-Note "ComfyUI $($Catalog.comfyui.version)"
        $zip = Join-Path $Runtime "downloads\ComfyUI-$($Catalog.comfyui.version).zip"
        Get-File $Catalog.comfyui.zip $zip $Catalog.comfyui.sha256
        New-Item -ItemType Directory -Force $NewComfy | Out-Null
        Invoke-Native "$env:SystemRoot\System32\tar.exe" @('-xf', $zip, '-C', $NewComfy, '--strip-components', '1') 'Unpacking ComfyUI'
        Set-Content -LiteralPath $marker -Value $Catalog.comfyui.version -Encoding ASCII
    } else {
        Write-Note "ComfyUI $($Catalog.comfyui.version) is there"
    }
    $py = Join-Path $NewComfy '.venv\Scripts\python.exe'
    if (-not (Test-Native $py @('-c', 'import sys'))) {
        Write-Note "Python $($Catalog.python)"
        Invoke-Native $Uv @('python', 'install', $Catalog.python) 'Installing Python'
        Invoke-Native $Uv @('venv', '--clear', '--python', $Catalog.python, (Join-Path $NewComfy '.venv')) 'Making the Python environment'
    }
    if (-not (Test-Native $py @('-c', 'import torch'))) {
        $old = Get-Location
        Set-Location $App
        try { $index = & $py -m comfyavatar.install torch-index --driver $Gpu.Driver --gpu $Gpu.Name } finally { Set-Location $old }
        if ($LASTEXITCODE -ne 0 -or -not $index) {
            throw "The NVIDIA driver ($($Gpu.Driver)) is too old for PyTorch. Update it (https://www.nvidia.com/Download/index.aspx), restart the PC and run the installer again."
        }
        Write-Note "PyTorch for this graphics card ($($index.Split('/')[-1]), about 3 GB)"
        Invoke-Native $Uv (@('pip', 'install', '--python', $py) + @($Catalog.torch.packages) + @('--index-url', $index)) 'Installing PyTorch'
    }
    Write-Note "ComfyUI's packages"
    Invoke-Native $Uv (@('pip', 'install', '--python', $py, '-r', (Join-Path $NewComfy 'requirements.txt')) + @($Catalog.extra_packages)) "Installing ComfyUI's packages"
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
    $s.IconLocation = "$env:SystemRoot\System32\imageres.dll,67"
    $s.Description = 'ComfyAvatar: pictures, video and LoRA training through ComfyUI'
    $s.Save()
    $lnk
}

# ---- main ------------------------------------------------------------------------------------------

$script:StepNo = 0
$script:StepCount = 0
try {
    Set-Location $App
    $Host.UI.RawUI.WindowTitle = 'ComfyAvatar setup'
    Write-Host 'ComfyAvatar setup' -ForegroundColor White
    Write-Log "setup started in $App"
    if ($App.Length -gt 110) {
        Write-Note "This folder's path is long ($($App.Length) characters). If the install fails, move the folder closer to the drive (for example C:\ComfyAvatar) and run it again." 'Yellow'
    }

    $gpu = Get-Gpu
    if (-not $gpu) {
        throw 'No NVIDIA graphics card was found, or its driver is not installed. ComfyAvatar needs an NVIDIA card with 6 GB or more and its driver (https://www.nvidia.com/Download/index.aspx).'
    }
    $ramGB = [int][math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / $GB)

    # What the window starts with: a ComfyUI named on the command line or in the config, else a new one.
    $configured = Get-ConfiguredComfy
    $mode = 'new'
    $existing = ''
    if ($ComfyDir) {
        $mode = 'existing'; $existing = $ComfyDir
    } elseif ($configured -and $configured.Dir -ne $NewComfy) {
        $mode = 'existing'; $existing = $configured.Dir
    }
    $startComfy = if ($mode -eq 'existing') { (Resolve-Comfy $existing).Dir } else { $NewComfy }
    if ($Packs) { $selected = $Packs } else {
        $selected = @($Catalog.packs | Where-Object { $_.default } | ForEach-Object { $_.id })
    }
    if ($startComfy) {
        $state = Get-PackState $startComfy
        $selected = @($selected) + @($Catalog.packs | Where-Object { $state[$_.id] -eq 0 } | ForEach-Object { $_.id }) | Select-Object -Unique
    }
    foreach ($p in $selected) {
        if (-not ($Catalog.packs | Where-Object { $_.id -eq $p })) {
            throw "There is no model pack '$p'. The packs are: $(($Catalog.packs | ForEach-Object { $_.id }) -join ', ')."
        }
    }

    if ($PreviewPicker) {
        Show-Picker -Gpu $gpu -RamGB $ramGB -Mode $mode -ExistingDir $existing -Selected $selected -PreviewPath $PreviewPicker | Out-Null
        Write-Host "drew the setup window into $PreviewPicker"
        exit 0
    }
    if ($Yes) {
        $choice = [pscustomobject]@{ Mode = $mode; ComfyDir = $startComfy; Packs = @($selected); Reuse = @($Reuse) }
    } else {
        $choice = Show-Picker -Gpu $gpu -RamGB $ramGB -Mode $mode -ExistingDir $existing -Selected $selected
        if (-not $choice) { Write-Host 'Setup cancelled; nothing was changed.'; exit 1 }
        if ($Reuse) { $choice.Reuse = @($choice.Reuse) + @($Reuse) }
    }

    $comfy = $null
    $py = $null
    if ($choice.Mode -eq 'existing') {
        $found = Resolve-Comfy $choice.ComfyDir
        if (-not $found) { throw "No ComfyUI (main.py) in $($choice.ComfyDir)." }
        if (-not $found.Python) { throw "No Python found beside the ComfyUI in $($found.Dir) (looked for .venv, venv and python_embeded)." }
        $comfy = $found.Dir
        $py = $found.Python
    }
    $packList = @($choice.Packs)
    $script:StepCount = 4 + $(if ($NoShortcut) { 0 } else { 1 })
    $needGB = (Get-DownloadBytes $packList $(if ($comfy) { $comfy } else { $NewComfy })) / $GB + $(if ($comfy) { 0 } else { $ComfyAndTorchGB })
    $freeGB = (Get-FreeBytes $App) / $GB
    if ($needGB + 5 -gt $freeGB) {
        throw ('This needs about {0:N0} GB and the drive has {1:N0} GB free. Free some space or choose fewer model packs.' -f ($needGB + 5), $freeGB)
    }

    Write-Step 'Getting the installer tool (uv)'
    $uv = Install-Uv

    if ($comfy) {
        Write-Step "Checking the ComfyUI in $comfy"
        Install-Extras $uv $py
    } else {
        Write-Step 'Installing ComfyUI, Python and PyTorch (the first time this takes a while)'
        $comfy = $NewComfy
        $py = Install-ComfyUI $uv $gpu
    }

    Write-Step $(if ($packList) { "Getting the models: $($packList -join ', ')" } else { 'No model packs chosen' })
    if ($packList) {
        $reuseArgs = @()
        foreach ($r in @($choice.Reuse)) { if ($r) { $reuseArgs += @('--reuse', $r) } }
        # With the window, a file that needs a Civitai sign-in opens in the browser and setup waits for it.
        if (-not $Yes) { $reuseArgs += '--browser' }
        Invoke-Native $py (@('-m', 'comfyavatar.install', 'get') + $packList + @('--comfy-dir', $comfy) + $reuseArgs) 'Getting the models'
    }

    Write-Step 'Writing the settings (config.local.json)'
    Invoke-Native $py @('-m', 'comfyavatar.install', 'config', '--comfy-dir', $comfy, '--python', $py) 'Writing the settings'

    if (-not $NoShortcut) {
        Write-Step 'Putting a ComfyAvatar shortcut on the desktop'
        Write-Note (New-Shortcut)
    }

    Write-Host ''
    Invoke-Native $py @('-m', 'comfyavatar.install', 'status', '--comfy-dir', $comfy) 'Listing the packs'
    Write-Host ''
    Write-Host 'ComfyAvatar is installed.' -ForegroundColor Green
    Write-Host 'Start it with the ComfyAvatar shortcut on the desktop (or ComfyAvatar.cmd in this folder).'
    Write-Host 'Run "Install ComfyAvatar" again at any time to add model packs.'
    Write-Log 'setup finished'
    if (-not $Yes) {
        $stillsReady = (Get-PackState $comfy)['stills'] -eq 0
        if ($stillsReady) {
            $answer = Read-Host 'Make a test picture now to see that it all works? (Y/n)'
            if ($answer -notmatch '^\s*n') {
                [void](Start-Native $PowerShellExe @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'menu.ps1'), '-Run', 'test'))
            }
        }
        Read-Host 'Press Enter to close this window' | Out-Null
    }
    exit 0
}
catch {
    Write-Host ''
    Write-Host "Setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Nothing is lost: run Install ComfyAvatar again and it goes on from where it stopped.'
    Write-Host "Details are in $LogFile"
    Write-Log "STOPPED: $($_.Exception.Message)"
    Write-Log ($_.ScriptStackTrace)
    if (-not $Yes) { Read-Host 'Press Enter to close this window' | Out-Null }
    exit 1
}

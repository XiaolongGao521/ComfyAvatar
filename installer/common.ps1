# Shared by install.ps1 and menu.ps1 (dot-sourced).

# Windows PowerShell by its full path, so a powershell.exe in the current folder is never the one that runs.
$PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

function Format-Arg([string]$Arg) {
    # One argument quoted the way Windows programs read their command line.
    if ($Arg -eq '') { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    $s = $Arg -replace '(\\*)"', '$1$1\"'
    $s = $s -replace '(\\+)$', '$1$1'
    '"' + $s + '"'
}

function Start-Native {
    # Run a program in this console window (its progress lines show as it writes them) and return its exit
    # code. Called as "& exe" inside a function, a program's output would become the function's return value.
    param([string]$Exe, [string[]]$Arguments, [string]$WorkingDirectory = (Get-Location).Path)
    $line = (@($Arguments) | ForEach-Object { Format-Arg $_ }) -join ' '
    if (-not $line) { $line = ' ' }
    $p = Start-Process -FilePath $Exe -ArgumentList $line -WorkingDirectory $WorkingDirectory -NoNewWindow -PassThru
    $null = $p.Handle   # keeps the exit code readable after the wait
    $window = [int]"$env:COMFYAVATAR_WINDOW"   # the setup window this works for, if any (0: none)
    while (-not $p.WaitForExit(1000)) {
        if ($window -and -not (Get-Process -Id $window -ErrorAction SilentlyContinue)) {
            # The window is gone without a goodbye: nobody sees this work any more, and it would block the next setup.
            Start-Process -FilePath "$env:SystemRoot\System32\taskkill.exe" -ArgumentList "/PID $($p.Id) /T /F" -WindowStyle Hidden -Wait
            exit 1
        }
    }
    $p.WaitForExit()
    $p.ExitCode
}

$GB = [double](1024 * 1024 * 1024)

function Format-GB([double]$Bytes) {
    if ($Bytes -le 0) { return '0 MB' }
    if ($Bytes -lt 0.1 * $GB) { return '{0:N0} MB' -f [Math]::Max(1.0, $Bytes / 1MB) }   # the figure sliders: 46 MB, not 0.0 GB
    '{0:N1} GB' -f ($Bytes / $GB)
}

# ---- ComfyUI and the pictures ($App is the folder of ComfyAvatar) ---------------------------------

function Get-Settings {
    # config.json with config.local.json over it: the ComfyUI folder, its Python and port, and the picture model in use.
    $cfg = @{ comfy_dir = $null; python = $null; port = 8189; output_dir = $null; profile = 'z-image'; comfy_args = @() }
    foreach ($name in @('config.json', 'config.local.json')) {
        $path = Join-Path $App $name
        if (Test-Path -LiteralPath $path) {
            $c = Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json
            foreach ($key in @('comfy_dir', 'python', 'port', 'output_dir')) { if ($c.$key) { $cfg[$key] = $c.$key } }
            if ($c.comfy_args) { $cfg.comfy_args = @($c.comfy_args | ForEach-Object { "$_" }) }
            if ($c.stills.profile) { $cfg.profile = $c.stills.profile }
        }
    }
    if (-not $cfg.python -and $cfg.comfy_dir) { $cfg.python = Join-Path $cfg.comfy_dir '.venv\Scripts\python.exe' }
    $cfg
}

function Get-SetsFolder($Settings) {
    # Where the pictures of the sets are: a folder for each set.
    if ($Settings.output_dir) { Join-Path $Settings.output_dir 'sets' } elseif ($Settings.comfy_dir) { Join-Path $Settings.comfy_dir 'output\sets' }
}

function Test-Port([int]$Port) {
    # Whether something answers on this port of this PC.
    $c = New-Object Net.Sockets.TcpClient
    try { return $c.ConnectAsync('127.0.0.1', $Port).Wait(400) -and $c.Connected } catch { return $false } finally { $c.Dispose() }
}

function Start-ComfyUI($Settings) {
    # Open ComfyUI in the browser, starting it if it does not run yet. Returns what to tell the user.
    # The port of the config: ComfyAvatar's commands then use this ComfyUI instead of starting a second one.
    $port = [int]$Settings.port
    if (Test-Port $port) { Start-Process -FilePath "http://127.0.0.1:$port/"; return 'ComfyUI is running already: its page opens in your browser.' }
    if (-not $Settings.comfy_dir -or -not (Test-Path -LiteralPath (Join-Path $Settings.comfy_dir 'main.py'))) {
        return "There is no main.py in $($Settings.comfy_dir): start your ComfyUI the way you usually do."
    }
    Start-Process -FilePath $Settings.python -ArgumentList ((@('main.py', '--listen', '127.0.0.1', '--port', "$port", '--auto-launch') + $Settings.comfy_args | ForEach-Object { Format-Arg $_ }) -join ' ') -WorkingDirectory $Settings.comfy_dir
    'ComfyUI starts in a black window of its own, and its page opens in your browser after about a minute. Close the black window to stop it.'
}

# ---- models already on this PC -------------------------------------------------------------------
# Found by looking, never changed: nothing here deletes, moves or opens a model file.

function Get-SubFolders([string]$Path) {
    # The folders directly in a folder; none where Windows does not let us look.
    try { return @([IO.Directory]::GetDirectories($Path)) } catch { return @() }
}

function Get-ModelFolders([string[]]$Comfy) {
    # The models folders to look in: those of the ComfyUI folders in $Comfy, the ones their
    # extra_model_paths.yaml names, then those of other ComfyUI, portable ComfyUI and Stability Matrix
    # folders that lie in the usual places: at the top of a drive or of the user's own folders, or one level down.
    $found = New-Object System.Collections.ArrayList
    $seen = @{}
    $add = {
        param([string]$Dir, [string]$Marks)
        try {
            if (-not [IO.Directory]::Exists($Dir)) { return }
            $full = [IO.Path]::GetFullPath($Dir).TrimEnd('\')
            if ($seen[$full.ToLower()]) { return }
            foreach ($mark in $Marks.Split(',')) {
                if ($mark -eq '' -or [IO.Directory]::Exists((Join-Path $full $mark))) {
                    $seen[$full.ToLower()] = $true
                    [void]$found.Add($full)
                    return
                }
            }
        } catch { }   # a path Windows refuses is not a models folder
    }
    $marks = 'diffusion_models,text_encoders,checkpoints,unet'
    foreach ($dir in $Comfy) {
        if (-not $dir) { continue }
        & $add (Join-Path $dir 'models') ''
        $yaml = Join-Path $dir 'extra_model_paths.yaml'
        if (Test-Path -LiteralPath $yaml) {
            foreach ($line in (Get-Content -LiteralPath $yaml -Encoding UTF8)) {
                if ($line -match '^\s+base_path:\s*["'']?([^"''#]+?)["'']?\s*(#.*)?$') { & $add $Matches[1] '' }
            }
        }
    }
    $tops = New-Object System.Collections.ArrayList
    foreach ($name in @('UserProfile', 'MyDocuments', 'Desktop')) { [void]$tops.Add([Environment]::GetFolderPath($name)) }
    [void]$tops.Add((Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads'))
    foreach ($drive in [IO.DriveInfo]::GetDrives()) {
        if ($drive.IsReady -and $drive.DriveType -eq 'Fixed') { [void]$tops.Add($drive.RootDirectory.FullName) }
    }
    $skip = '^(Windows.*|Program Files.*|ProgramData|\$.*|System Volume Information|Recovery|PerfLogs|Users|AppData)$'
    foreach ($top in $tops) {
        if (-not $top) { continue }
        foreach ($one in (Get-SubFolders $top)) {
            if ((Split-Path $one -Leaf) -match $skip) { continue }
            foreach ($dir in (@($one) + (Get-SubFolders $one))) {
                & $add (Join-Path $dir 'models') $marks
                & $add (Join-Path $dir 'ComfyUI\models') $marks
                & $add (Join-Path $dir 'Data\Models') 'StableDiffusion,DiffusionModels'
            }
        }
    }
    $found.ToArray()
}

function Get-OtherLinks([string]$Path) {
    # The other places on the drive that hold this same file (the installer links a file it finds
    # instead of copying it): its space is free only once all of them are deleted.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $lines = @(& "$env:SystemRoot\System32\fsutil.exe" hardlink list $Path 2>$null) } catch { $lines = @() } finally { $ErrorActionPreference = $old }
    $drive = [IO.Path]::GetPathRoot($Path).TrimEnd('\')
    @($lines | Where-Object { $_ -like '\*' } | ForEach-Object { $drive + $_.Trim() } | Where-Object { $_ -ne $Path })
}

function Find-Models($Catalog, [string]$App, [string[]]$Folders) {
    # The model files in these folders. Kind: 'pack' (a file of the packs, by its name and size),
    # 'unfinished' (a download of one that was interrupted) or 'other' (a model setup did not bring).
    $ids = @{}
    foreach ($p in $Catalog.files.PSObject.Properties) { $ids[$p.Value.name.ToLower()] = $p.Name }
    $looked = @{}
    foreach ($folder in (@($Folders) + (Join-Path $App 'studio\models'))) {
        if (-not $folder -or -not (Test-Path -LiteralPath $folder)) { continue }
        foreach ($f in (Get-ChildItem -LiteralPath $folder -Recurse -Depth 4 -File -ErrorAction SilentlyContinue)) {
            if ($looked[$f.FullName.ToLower()]) { continue }
            $looked[$f.FullName.ToLower()] = $true
            $id = $ids[$f.Name.ToLower()]
            $part = if ($f.Name -like '*.part') { $ids[$f.BaseName.ToLower()] }
            $kind = $null
            if ($id -and $f.Length -eq [int64]$Catalog.files.$id.size) { $kind = 'pack' }
            elseif ($part) { $kind = 'unfinished'; $id = $part }
            elseif ($f.Length -ge 1MB -and $f.Extension -match '^\.(safetensors|sft|ckpt|pt|pth|bin|gguf|onnx)$') { $kind = 'other'; $id = $null }
            if (-not $kind) { continue }
            [pscustomobject]@{
                Kind = $kind; Id = $id; Name = $f.Name; Path = $f.FullName; Folder = $folder; Bytes = [int64]$f.Length
                Packs = @($Catalog.packs | Where-Object { $id -and $_.files -contains $id } | ForEach-Object { $_.title })
                Links = @(if ($kind -eq 'pack') { Get-OtherLinks $f.FullName })
            }
        }
    }
}

function Get-ModelNote($Model) {
    # What the user should know before deleting the file, in one line.
    $note = switch ($Model.Kind) {
        'pack' { 'Used by: ' + ($Model.Packs -join '; ') }
        'unfinished' { 'Unfinished download: setup goes on with it, or delete it' }
        default { 'Not from ComfyAvatar setup' }
    }
    if ($Model.Links) { $note += ". To free its space, delete it here too: $($Model.Links -join ' and ')" }
    $note
}

$UninstallHelp = 'To uninstall a model, delete its file. Keep a file that a pack you still use needs. Then run Install ComfyAvatar once, so the settings no longer name it.'

function Show-InFolder([string]$Path) {
    # Open the file's folder with the file selected.
    if (Test-Path -LiteralPath $Path) { Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "/select,`"$Path`"" }
    else { Write-Host "$Path is not there any more." }
}

function Write-Models($Models) {
    # The list in this window, numbered.
    $n = 0
    $folder = $null
    foreach ($m in $Models) {
        $n++
        if ($m.Folder -ne $folder) { $folder = $m.Folder; Write-Host ''; Write-Host $folder -ForegroundColor Cyan }
        Write-Host ('  {0,3}  {1,8}  {2}' -f $n, (Format-GB $m.Bytes), $m.Path.Substring($m.Folder.Length).TrimStart('\'))
        Write-Host "                 $(Get-ModelNote $m)" -ForegroundColor DarkGray
    }
    if (-not $n) { Write-Host 'No model files were found.' }
}

# The setup window. install.ps1 dot-sources this file and calls Show-Setup; its functions and variables are in reach here.
#
# guide.ps1 is the page Start here and what it starts. The window itself installs nothing: Install starts "install.ps1 -Yes -Events ..." hidden, reads its output line by
# line and draws it. Everything slow (that worker, the look for model files, the test picture) runs beside the window,
# and one timer (Watch-Work) collects what they have to say, so the window never hangs.

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Xaml, System.Windows.Forms

$Palettes = @{
    light = @{
        Bg = '#FBFCFC'; Rail = '#F1F4F3'; RailHover = '#E6EBEA'; RailSelected = '#DDE5E3'; Surface = '#FFFFFF'
        Control = '#FFFFFF'; ControlHover = '#F1F5F4'; ControlPressed = '#E6ECEA'; Stroke = '#DCE2E0'; StrokeStrong = '#7F8B88'
        Text = '#1A1F1E'; Text2 = '#56615E'; Text3 = '#949E9B'; Thumb = '#B4BEBB'; Track = '#DCE4E2'
        Accent = '#0B6E69'; AccentHover = '#0E7E78'; AccentPressed = '#095A56'; AccentSoft = '#E3F1EF'; OnAccent = '#FFFFFF'; Focus = '#1A1F1E'
        Good = '#1B7A43'; Warn = '#8A5600'; Danger = '#B3261E'; DangerSoft = '#FBE9E7'
    }
    dark = @{
        Bg = '#1D2120'; Rail = '#171A1A'; RailHover = '#232828'; RailSelected = '#2B3231'; Surface = '#242928'
        Control = '#2C3231'; ControlHover = '#353C3B'; ControlPressed = '#282E2D'; Stroke = '#363E3C'; StrokeStrong = '#87938F'
        Text = '#F0F4F3'; Text2 = '#AEB8B5'; Text3 = '#6D7774'; Thumb = '#505A57'; Track = '#3A4341'
        Accent = '#5CC8BE'; AccentHover = '#72D3CA'; AccentPressed = '#4BB3A9'; AccentSoft = '#1F3533'; OnAccent = '#06211F'; Focus = '#F0F4F3'
        Good = '#79CF9D'; Warn = '#E8B962'; Danger = '#F3A49C'; DangerSoft = '#3D2422'
    }
}

$StepNames = [ordered]@{ tools = 'Get the installer tool'; comfy = ''; models = 'Get the models'; settings = 'Write the settings'; shortcut = 'Add the desktop shortcut' }
$Marks = @{   # a glyph of Windows' icon font, the colour it is drawn in, and what a screen reader says for it
    good = @([char]0xE73E, 'Good', 'Done'); done = @([char]0xEC61, 'Good', 'Done'); warn = @([char]0xE7BA, 'Warn', 'Warning'); bad = @([char]0xEA39, 'Danger', 'Error')
    info = @([char]0xE946, 'Text2', 'Information'); person = @([char]0xE77B, 'Text2', 'Account'); folder = @([char]0xE8B7, 'Accent', 'On this PC')
    wait = @([char]0xECCA, 'Text3', 'Not started'); skip = @([char]0xE72A, 'Warn', 'Skipped'); get = @([char]0xE896, 'Accent', 'Downloading')
}

# ---- small helpers -------------------------------------------------------------------------------

function Get-ThemeColors([string]$Name) {
    if ($Name -ne 'contrast') { return $Palettes[$Name] }
    $c = [Windows.SystemColors]
    $map = @{}
    foreach ($key in $Palettes.light.Keys) { $map[$key] = $c::WindowColor }
    foreach ($key in @('Text', 'Text2', 'Stroke', 'StrokeStrong', 'Thumb', 'Good', 'Warn', 'Danger')) { $map[$key] = $c::WindowTextColor }
    foreach ($key in @('Accent', 'AccentHover', 'AccentPressed', 'Focus')) { $map[$key] = $c::HighlightColor }
    $map.OnAccent = $c::HighlightTextColor
    $map.Text3 = $c::GrayTextColor
    $map
}

function Get-WindowsTheme {
    if ([Windows.SystemParameters]::HighContrast) { return 'contrast' }
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
    $light = (Get-ItemProperty -Path $key -Name AppsUseLightTheme -ErrorAction SilentlyContinue).AppsUseLightTheme
    if ($light -eq 0) { 'dark' } else { 'light' }
}

function Set-Theme([string]$Name) {
    $colors = Get-ThemeColors $Name
    foreach ($key in $colors.Keys) {
        $brush = New-Object Windows.Media.SolidColorBrush ([Windows.Media.Color][Windows.Media.ColorConverter]::ConvertFromString("$($colors[$key])"))
        $brush.Freeze()
        $Window.Resources[$key] = $brush.PSObject.BaseObject   # the brush itself, not PowerShell's wrapper
    }
}

function Set-Shown($Element, [bool]$Shown) { $Element.Visibility = if ($Shown) { 'Visible' } else { 'Collapsed' } }

function Set-Words($Element, [string]$Text) {
    # The text, or nothing at all where there is none. Unchanged text is left alone, so a screen reader does not repeat it.
    if ($Element.Text -ne $Text) { $Element.Text = $Text }
    Set-Shown $Element ($Text -ne '')
}

function Set-Mark($Icon, [string]$Kind) {
    $Icon.Text = [string]$Marks[$Kind][0]
    [Windows.Automation.AutomationProperties]::SetName($Icon, $Marks[$Kind][2])
    $Icon.SetResourceReference([Windows.Controls.TextBlock]::ForegroundProperty, $Marks[$Kind][1])
}

function New-Row([string]$Template, [string[]]$Parts) {
    # One of the row templates of window.xaml, with its named parts.
    $row = @{ Root = $Window.Resources[$Template].LoadContent() }
    foreach ($part in $Parts) { $row[$part] = $row.Root.FindName($part) }
    $row
}

function Add-Row($Panel, $Row) {
    if ($Row.Root -is [Windows.Controls.Border] -and -not $Panel.Children.Count) { $Row.Root.BorderThickness = 0 }   # no line above the first
    [void]$Panel.Children.Add($Row.Root)
}

function Format-Left([double]$Seconds) {
    if ($Seconds -lt 60) { return 'Less than a minute left' }
    $min = [int][math]::Ceiling($Seconds / 60)
    if ($min -lt 60) { return "About $min min left" }
    'About {0} h {1} min left' -f [math]::Floor($min / 60), ($min % 60)
}

function Format-Count([int]$N, [string]$One) { if ($N -eq 1) { "1 $One" } else { "$N ${One}s" } }

function Open-Page([string]$Url) {
    # Only pages of the catalog come here; anything that is not an https address is not opened.
    if ($Url -notmatch '^https://[a-z0-9.-]+/') { return }
    Start-Process -FilePath $Url
}

function Get-DownloadsFolder {
    try { return (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path } catch { return (Join-Path $env:USERPROFILE 'Downloads') }
}

function Write-Output2([string]$Line) {
    # The details: what the worker prints, in the window and in a file to send along with a question.
    if ($S.LogFile) { $S.LogFile.WriteLine($Line) }
    [void]$S.Lines.Add($Line)
    if ($S.Lines.Count -gt 3000) { $S.Lines.RemoveRange(0, 1000); $W.Log.Text = ($S.Lines -join "`r`n") + "`r`n" }
    else { $W.Log.AppendText("$Line`r`n") }
    $W.Log.ScrollToEnd()
}

# ---- work beside the window ----------------------------------------------------------------------

function Start-Beside([string]$Exe, [string[]]$Arguments, [scriptblock]$OnLine, [scriptblock]$OnExit) {
    # A hidden program whose lines reach $OnLine as they come; $OnExit gets its exit code.
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.Arguments = (@($Arguments) | ForEach-Object { Format-Arg $_ }) -join ' '
    $info.WorkingDirectory = $App
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = New-Object Text.UTF8Encoding $false
    $info.StandardErrorEncoding = New-Object Text.UTF8Encoding $false
    $info.EnvironmentVariables['COMFYAVATAR_WINDOW'] = "$PID"   # it ends when this window does: see Start-Native
    $p = [Diagnostics.Process]::Start($info)
    $p.StandardInput.Close()   # nobody is there to answer a question
    $S.Job = @{ Process = $p; OnLine = $OnLine; OnExit = $OnExit; Ended = $null
                Readers = @(@{ From = $p.StandardOutput; Next = $p.StandardOutput.ReadLineAsync() }, @{ From = $p.StandardError; Next = $p.StandardError.ReadLineAsync() }) }
}

function Read-Job {
    $job = $S.Job
    if (-not $job) { return }
    $open = $false
    foreach ($r in $job.Readers) {
        for ($n = 0; $r.Next -and $r.Next.IsCompleted -and $n -lt 200; $n++) {
            $line = if ($r.Next.IsFaulted) { $null } else { $r.Next.Result }
            if ($null -eq $line) { $r.Next = $null } else { $r.Next = $r.From.ReadLineAsync(); & $job.OnLine $line }
        }
        if ($r.Next) { $open = $true }
    }
    if (-not $job.Process.HasExited) { return }
    if (-not $job.Ended) { $job.Ended = Get-Date }
    # A program it left running may hold its output open: two seconds after the end, that is no reason to wait.
    if ($open -and ((Get-Date) - $job.Ended).TotalSeconds -lt 2) { return }
    $code = $job.Process.ExitCode
    $S.Job = $null
    & $job.OnExit $code
}

function Stop-Job2 {
    # Our own worker and the programs it started, nothing else.
    $job = $S.Job
    if (-not $job -or $job.Process.HasExited) { return }
    Start-Process -FilePath "$env:SystemRoot\System32\taskkill.exe" -ArgumentList "/PID $($job.Process.Id) /T /F" -WindowStyle Hidden -Wait
}

function Start-Scan {
    # Look for model files on this PC (Find-Models of common.ps1) in a thread of its own.
    if ($S.Scan) { $S.ScanAgain = $true; return }
    $ps = [PowerShell]::Create()
    [void]$ps.AddScript({
        param($Common, $CatalogFile, $App, $Comfy, $Extra)
        $ErrorActionPreference = 'Stop'
        . $Common
        $catalog = Get-Content -Raw -Encoding UTF8 -LiteralPath $CatalogFile | ConvertFrom-Json
        $folders = @(Get-ModelFolders $Comfy) + @($Extra | Where-Object { $_ })
        @{ Folders = $folders; Models = @(Find-Models $catalog $App $folders) }
    })
    $comfy = @($S.Dir, $NewComfyDir, $S.Start.ExistingDir) | Where-Object { $_ } | Select-Object -Unique
    foreach ($arg in @((Join-Path $PSScriptRoot 'common.ps1'), (Join-Path $PSScriptRoot 'models.json'), $App, @($comfy), @($S.Extra))) { [void]$ps.AddArgument($arg) }
    $S.Scan = @{ Shell = $ps; Result = $ps.BeginInvoke() }
    Show-Scanning
}

function Test-FirstScan { $S.Scan -and $S.ScanTime -eq [datetime]::MinValue }   # nothing is known yet: later looks go on with the last result

function Read-Scan {
    if (-not $S.Scan -or -not $S.Scan.Result.IsCompleted) { return }
    $shell = $S.Scan.Shell
    $S.ScanError = ''
    try { $out = $shell.EndInvoke($S.Scan.Result); $S.Found = @($out[0].Models); $S.Folders = @($out[0].Folders) }
    catch { $S.ScanError = $_.Exception.GetBaseException().Message }
    $shell.Dispose()
    $S.Scan = $null
    $S.ScanTime = Get-Date
    if ($S.ScanAgain) { $S.ScanAgain = $false; Start-Scan; return }
    Use-Scan
}

function Update-Scan {
    # Look again when the last look is a while ago: the user may have deleted files since.
    if (-not $S.Scan -and -not $S.Start.Preview -and ((Get-Date) - $S.ScanTime).TotalSeconds -gt 2) { Start-Scan }
}

function Use-Scan {
    if (-not $W.HaveDir.Text) {
        # A ComfyUI that was found is a better start than an empty box.
        foreach ($folder in $S.Folders) {
            $c = if ((Split-Path $folder -Leaf) -eq 'models') { Resolve-Comfy (Split-Path $folder) }
            if ($c -and $c.Python -and $c.Dir -ne $NewComfyDir) { $W.HaveDir.Text = $c.Dir; break }
        }
    }
    Show-Scanning
    Read-ComfyChoice
    Set-FittingPacks
    Update-Choose
    Update-Models
}

function Show-Scanning {
    $busy = [bool]$S.Scan
    Set-Shown $W.ScanBar ($busy -and $W.UseFound.IsChecked)
    Set-Shown $W.ModelsBar ($busy -and -not $S.Found.Count)
    if ($busy) { Update-Foot }
}

# ---- choose ------------------------------------------------------------------------------------------

function Test-NewComfyReady { Test-Path -LiteralPath (Join-Path $NewComfyDir '.venv\Scripts\python.exe') }

function Get-Copies {
    # file id -> where a copy of it lies on this PC; none when the user does not want those used.
    $have = @{}
    if ($W.UseFound.IsChecked) { foreach ($m in $S.Found) { if ($m.Kind -eq 'pack' -and -not $have[$m.Id]) { $have[$m.Id] = $m.Path } } }
    $have
}

function Get-Ticked { @($Catalog.packs | Where-Object { $S.Rows[$_.id].Check.IsChecked } | ForEach-Object { $_.id }) }

function Initialize-Choose {
    $W.ComfyNewText.Text = "$NewComfyDir. $(if (Test-NewComfyReady) { 'It is there already.' } else { "With Python and PyTorch, about $ComfyAndTorchGB GB." })"
    $S.Rows = @{}
    $S.Filling = $true
    foreach ($pack in $Catalog.packs) {
        $row = New-Row 'PackRow' @('Check', 'Name', 'About', 'Notes', 'State', 'StateIcon', 'StateText', 'Size', 'SizeNote', 'Files')
        $row.Name.Text = $pack.title
        $row.About.Text = $pack.text
        $row.Notes.Text = "$($pack.notes)"
        [Windows.Automation.AutomationProperties]::SetName($row.Check, $pack.title)
        [Windows.Automation.AutomationProperties]::SetHelpText($row.Check, "$($pack.text) $($pack.notes)")
        [Windows.Automation.AutomationProperties]::SetName($row.Files, "Show the files of $($pack.title)")
        $row.Check.IsChecked = if ($S.Start.Packs) { $S.Start.Packs -contains $pack.id } else { [bool](Test-DefaultPack $pack $S.Start.Gpu $S.Start.RamGB) }
        $row.Wanted = $row.Check.IsChecked
        $row.Check.Tag = $pack.id
        # Checked and Unchecked, not Click: a screen reader ticks a box without a click.
        $ticked = { if (-not $S.Filling) { $S.Touched = $true; $S.LeftOut = @(); $S.Rows[$this.Tag].Wanted = $this.IsChecked; Update-Choose } }
        $row.Check.add_Checked($ticked)
        $row.Check.add_Unchecked($ticked)
        $row.Files.add_Click({ Show-Page 'models' })
        $S.Rows[$pack.id] = $row
        Add-Row $W.PackRows $row
    }
    $W.Shortcut.IsChecked = -not $S.Start.NoShortcut
    $W.HaveDir.Text = $S.Start.ExistingDir
    $W.ComfyNew.IsChecked = $S.Start.Mode -eq 'new'
    $W.ComfyHave.IsChecked = $S.Start.Mode -ne 'new'
    $S.Filling = $false
}

function Show-Blocker {
    # What is wrong with this PC or folder, also on the page of choices. The guide has the buttons for it.
    $wrong = @(Get-Checks | Where-Object { $_.Kind -ne 'good' } | ForEach-Object { $_.Text })
    Set-Words $W.BlockerText (Join-Path2 ($wrong -join "`n"))
    Set-Shown $W.Blocker ($wrong.Count -gt 0)
}

function Read-ComfyChoice {
    # Which ComfyUI is chosen: $S.Dir ('' while that choice is not usable), and the words under the folder box.
    $new = [bool]$W.ComfyNew.IsChecked
    Set-Shown $W.HavePanel (-not $new)
    if ($new) { $S.Dir = $NewComfyDir; return }
    $S.Dir = ''
    $c = Resolve-Comfy $W.HaveDir.Text
    $kind = 'bad'
    if (-not $W.HaveDir.Text.Trim()) { $kind = 'info'; $text = 'Choose the folder.' }
    elseif (-not $c) { $text = 'There is no main.py in this folder.' }
    elseif (-not $c.Python) { $text = "ComfyUI is there, but its Python was not found (looked for .venv, venv and python_embeded)." }
    else {
        $S.Dir = $c.Dir
        $version = try { if ((Get-Content -Raw -LiteralPath (Join-Path $c.Dir 'comfyui_version.py') -ErrorAction Stop) -match '__version__\s*=\s*"([\d.]+)') { $Matches[1] } } catch { }
        $kind = 'good'
        $text = "ComfyUI $version found, with its Python.".Replace('  ', ' ')
    }
    Set-Mark $W.HaveIcon $kind
    $W.HaveText.Text = $text
}

function Update-Choose {
    if ($S.Filling) { return }
    Read-ComfyChoice
    $goal = if ($S.Dir) { $S.Dir } else { $NewComfyDir }
    $state = Get-PackState $goal
    $have = Get-Copies
    $S.Filling = $true
    foreach ($pack in $Catalog.packs) {
        $row = $S.Rows[$pack.id]
        $installed = $state[$pack.id] -eq 0
        $row.Check.IsEnabled = -not $installed
        $row.Check.IsChecked = $installed -or $row.Wanted
        $missing = @($pack.files | Where-Object { -not (Test-Model $_ $goal) })
        $toGet = @($missing | Where-Object { -not $have[$_] })
        $bytes = [double]0
        foreach ($id in $toGet) { $bytes += [int64]$Catalog.files.$id.size }
        $login = @($toGet | Where-Object { $Catalog.files.$_.login })
        $warning = Get-PackWarning $pack $S.Start.Gpu $S.Start.RamGB
        $row.Size.Text = if ($installed) { '' } elseif ($toGet) { Format-GB $bytes } else { 'No download' }
        Set-Words $row.SizeNote $(if (-not $installed -and $toGet.Count -and $toGet.Count -lt $missing.Count) { 'to download' })
        Set-Shown $row.Files $installed
        Set-Shown $row.Notes ([bool]$pack.notes -and $row.Check.IsChecked -and -not $installed)
        if ($installed) { $kind = 'good'; $text = 'Installed' }
        elseif ($warning) { $kind = 'warn'; $text = $warning }
        elseif ($login) { $kind = 'person'; $text = 'You download one of its files yourself, from its page on Civitai with a free account. Setup takes it from your Downloads folder.' }
        elseif (-not $toGet) { $kind = 'folder'; $text = 'All its files are on this PC already.' }
        elseif ($toGet.Count -lt $missing.Count) { $kind = 'folder'; $text = "$($missing.Count - $toGet.Count) of its $(Format-Count $pack.files.Count 'file') on this PC already." }
        else { $kind = ''; $text = '' }
        Set-Shown $row.State ([bool]$text)
        if ($text) { Set-Mark $row.StateIcon $kind; $row.StateText.Text = $text }
    }
    $S.Filling = $false
    $anyInstalled = @($Catalog.packs | Where-Object { $state[$_.id] -eq 0 }).Count
    $W.ChooseTitle.Text = if ($anyInstalled) { 'Change your ComfyAvatar setup' } else { 'Set up ComfyAvatar' }
    Update-FoundRows $goal
    $S.InstalledNow = @($Catalog.packs | Where-Object { $state[$_.id] -eq 0 } | ForEach-Object { $_.id })
    Show-Blocker
    if ($S.Page -eq 'guide') { Update-Guide } else { Update-Foot }
}

function Update-FoundRows([string]$Goal) {
    $W.FoundRows.Children.Clear()
    $S.Reuse = @()
    if (-not $W.UseFound.IsChecked) { $W.FoundText.Text = 'Every file is downloaded, also those that are here.'; return }
    if (Test-FirstScan) { $W.FoundText.Text = 'Looking for model files on this PC...'; return }
    $S.Reuse = @(Get-ReuseFolders $S.Found (Get-Ticked) $Goal)
    $W.FoundText.Text = if ($S.ScanError) { "The search stopped: $($S.ScanError)" }
        elseif ($S.Reuse) { 'Files found in these folders are linked, or copied from another drive. The originals stay where they are.' }
        else { 'None of the files still to download were found on this PC.' }
    foreach ($folder in (@($S.Reuse) + @($S.Extra) | Where-Object { $_ } | Select-Object -Unique)) {
        $row = New-Row 'FolderRow' @('Name', 'Detail')
        $row.Name.Text = $folder
        $row.Name.ToolTip = $folder
        $here = @($S.Found | Where-Object { $_.Kind -eq 'pack' -and $_.Folder -eq $folder })
        $row.Detail.Text = if ($here) { Format-Count $here.Count 'usable file' } else { 'no usable file' }
        Add-Row $W.FoundRows $row
    }
}

function Find-Obstacle {
    # Why Install cannot start yet, or nothing.
    if ($S.Making) { return 'Pictures are being made. Wait until they are done, or stop them on Start here.' }
    if ($S.Job -and $S.Phase -ne 'install') { return 'One moment...' }
    if (-not $S.Dir) { return 'Choose the ComfyUI folder first.' }
    $bad = @(Get-Checks | Where-Object { $_.Kind -eq 'bad' })
    if ($bad) { return $bad[0].Short }
    if ((Test-FirstScan) -and $W.UseFound.IsChecked) { return 'Looking for model files on this PC...' }
    Get-SpaceProblem (Get-DriveNeeds (Get-Ticked) $S.Dir ([bool]$W.ComfyNew.IsChecked) (Get-Copies))
}

# ---- the pages and the bottom bar ----------------------------------------------------------------

function Show-Page([string]$Page) {
    $S.Page = $Page
    $pages = @{ guide = $W.PageGuide; choose = $W.PageChoose; install = $W.PageInstall; finish = $W.PageFinish; use = $W.PageUse; models = $W.PageModels }
    $navs = @{ guide = $W.NavGuide; choose = $W.NavChoose; install = $W.NavInstall; finish = $W.NavFinish; use = $W.NavUse; models = $W.NavModels }
    foreach ($key in $pages.Keys) { Set-Shown $pages[$key] ($key -eq $Page) }
    $W.NavChoose.IsEnabled = $S.Phase -ne 'install'
    $W.NavInstall.IsEnabled = $S.Phase -eq 'install'
    $W.NavFinish.IsEnabled = $S.Phase -eq 'finish'
    $navs[$Page].IsChecked = $true
    if ([Windows.SystemParameters]::ClientAreaAnimation -and -not $S.Start.Preview) {
        $fade = New-Object Windows.Media.Animation.DoubleAnimation 0.35, 1, ([Windows.Duration][TimeSpan]::FromMilliseconds(180))
        $fade.EasingFunction = New-Object Windows.Media.Animation.ExponentialEase
        $pages[$Page].BeginAnimation([Windows.UIElement]::OpacityProperty, $fade)
    }
    if ($Page -eq 'models') { Update-Models; Update-Scan }
    if ($Page -eq 'use') { Update-UseData }
    if ($Page -eq 'guide') { Update-GuideState; Update-Guide }
    if ($Page -eq 'choose') { Update-Place; Show-Blocker }
    Update-Foot
}

function Set-Button($Button, [string]$Text, [bool]$Enabled = $true) {
    Set-Shown $Button ($Text -ne '')
    if ($Button.Content -ne $Text) { $Button.Content = $Text }
    $Button.IsEnabled = $Enabled
}

function Set-Foot([string]$Title, [string]$Text, [string]$Third, [string]$Second, [string]$First, [bool]$Enabled = $true) {
    Set-Words $W.FootTitle $Title
    Set-Words $W.FootText $Text
    Set-Button $W.Third $Third
    Set-Button $W.Second $Second
    Set-Button $W.First $First $Enabled
}

function Update-Foot {
    switch ($S.Page) {
        'guide' { $f = @(Get-GuideFoot); Set-Foot $f[0] $f[1] '' $f[2] $f[3] $f[4] }
        'choose' {
            $why = Find-Obstacle
            $goal = if ($S.Dir) { $S.Dir } else { $NewComfyDir }
            $bytes = Get-Bytes
            $drive = [IO.Path]::GetPathRoot($goal)
            $title = if ($bytes -gt 0) { "$(Format-GB $bytes) to download" } else { 'Nothing to download' }
            Set-Foot $title $(if ($why) { $why } else { "$(Format-GB (Get-FreeBytes $goal)) free on $($drive.TrimEnd('\'))" }) '' 'Cancel' 'Install' (-not $why)
        }
        'install' {
            if ($S.Stopping) { Set-Foot 'Stopping...' '' '' '' '' }
            elseif ($S.AskStop) { Set-Foot 'Stop the installation?' 'What has arrived is kept. Setup goes on from there next time.' '' 'Stop' 'Keep going' }
            else { Set-Foot '' 'You can keep using the PC. It does not go to sleep meanwhile. Closing this window stops the installation.' '' 'Stop' '' }
        }
        'finish' {
            $log = if ($S.LogPath) { 'Open log' } else { '' }
            if ($S.Outcome -eq 'done') { Set-Foot '' '' $log 'Close' $(if ($S.CanTest -and -not $S.FirstMade) { 'Make my first picture' } else { 'Next' }) (-not $S.Job) }
            else { Set-Foot '' '' $log 'Close' $(if ($S.Outcome -eq 'stopped') { 'Continue' } else { 'Try again' }) }
        }
        'use' {
            $free = -not $S.Job
            if ($S.UseSaving) { Set-Foot 'Saving...' '' '' '' '' }
            elseif ($S.AskSave) { Set-Foot 'Save the changes?' '' '' 'Discard' 'Save' $free }
            elseif (Get-UseChanges) { Set-Foot 'Not saved yet' $(if ($S.Phase -eq 'install') { 'You can save once the installation is done.' }) '' 'Undo' 'Save' $free }
            else { Set-Foot '' 'For everything made from now on. Finished pictures and clips stay as they are.' '' $(if ($S.Start.Page -eq 'use' -and $S.Phase -eq 'choose') { 'Close' } else { '' }) '' }
        }
        'models' {
            $sum = [double]0
            foreach ($m in $S.Found) { $sum += $m.Bytes }
            $close = if ($S.Start.Page -eq 'models' -and $S.Phase -eq 'choose') { 'Close' } else { '' }
            Set-Foot $(if ($S.Found) { "$(Format-Count $S.Found.Count 'file'), $(Format-GB $sum)" }) $(if ($S.Scan) { 'Looking...' }) '' 'Look again' $close
        }
    }
}

function Invoke-First {
    switch ($S.Page) {
        'guide' { Invoke-GuideFirst }
        'choose' { Start-Install }
        'install' { $S.AskStop = $false; $S.CloseAfter = $false; Update-Foot }
        'finish' {
            if ($S.Outcome -eq 'done') { $go = $S.CanTest -and -not $S.FirstMade; Show-Page 'guide'; if ($go) { Start-Making 'first' } }
            else { Start-Install }
        }
        'use' { $S.CloseSaved = $S.AskSave; $S.AskSave = $false; Invoke-Use (Get-UseChanges) }
        'models' { $Window.Close() }
    }
}

function Invoke-Second {
    switch ($S.Page) {
        'guide' { Invoke-GuideSecond }
        'install' {
            if (-not $S.AskStop) { $S.AskStop = $true; Update-Foot; [void]$W.First.Focus(); return }
            $S.Stopping = $true
            Update-Foot
            Stop-Job2
        }
        'use' {
            $close = $S.AskSave -or -not (Get-UseChanges)
            $S.AskSave = $false
            Show-Use
            if ($close) { $Window.Close() }
        }
        'models' { Start-Scan; Update-Foot }
        default { $Window.Close() }
    }
}

# ---- install -----------------------------------------------------------------------------------------

function Start-Install {
    if (Find-Obstacle) { Show-Page 'choose'; return }
    $ticked = Get-Ticked
    $new = [bool]$W.ComfyNew.IsChecked
    $setup = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'install.ps1'), '-Yes', '-Events',
               '-Packs', $(if ($ticked) { $ticked -join ',' } else { 'none' }), '-SkipFile', $S.SkipFile)
    if ($new) { $setup += '-NewComfy' } else { $setup += @('-ComfyDir', $S.Dir) }
    if ($S.Reuse) { $setup += @('-Reuse', (($S.Reuse -join '|') + '|')) }
    if (-not $W.Shortcut.IsChecked) { $setup += '-NoShortcut' }
    New-Item -ItemType Directory -Force $Runtime | Out-Null
    Remove-Item -LiteralPath $S.SkipFile -ErrorAction SilentlyContinue
    if ($S.LogFile) { $S.LogFile.Dispose() }
    $S.LogPath = Join-Path $Runtime 'setup-details.log'
    $S.LogFile = New-Object IO.StreamWriter $S.LogPath, $false, (New-Object Text.UTF8Encoding $true)
    $S.LogFile.AutoFlush = $true
    Initialize-Progress $ticked $new
    Start-Beside $PowerShellExe $setup { param($line) Read-WorkerLine $line } { param($code) Complete-Install $code }
    $S.Phase = 'install'
    Set-Awake $true
    Show-Page 'install'
}

function Initialize-Progress([string[]]$Ticked, [bool]$New) {
    # The rows of the install page, and how much each piece of work counts in the overall line: by its bytes.
    $S.Ticked = $Ticked
    $S.Lines.Clear()
    $W.Log.Clear()
    foreach ($key in @('AskStop', 'Stopping', 'CloseAfter')) { $S[$key] = $false }
    $S.Problem = ''; $S.LastError = ''; $S.StepNow = ''; $S.FileNow = ''; $S.Rate = [double]0; $S.Best = [double]0; $S.Outcome = ''
    $S.New = $New
    $S.ComfyReady = -not $New -or (Test-NewComfyReady)
    $S.FreeAtStart = Get-FreeBytes $App
    $S.Steps = [ordered]@{}
    $W.StepRows.Children.Clear()
    foreach ($id in $StepNames.Keys) {
        if ($id -eq 'shortcut' -and -not $W.Shortcut.IsChecked) { continue }
        $row = New-Row 'StepRow' @('Spin', 'Mark', 'Name', 'Detail', 'Under')
        $row.Title = if ($id -ne 'comfy') { $StepNames[$id] } elseif ($New) { 'Install ComfyUI, Python and PyTorch' } else { 'Check your ComfyUI' }
        $row.Name.Text = $row.Title
        $row.Part = [double]0
        $row.Weight = [double]$(if ($id -eq 'comfy' -and -not $S.ComfyReady) { $ComfyAndTorchGB * $GB } elseif ($id -eq 'models') { 0 } else { 0.05 * $GB })
        Set-Mark $row.Mark 'wait'
        $S.Steps[$id] = $row
        Add-Row $W.StepRows $row
    }
    $S.Warnings = @()
    $have = Get-Copies
    $S.Files = [ordered]@{}
    $S.SignIns = [ordered]@{}
    $W.SignInRows.Children.Clear()
    $todo = @($Catalog.packs | Where-Object { $Ticked -contains $_.id } | ForEach-Object { $_.files } | Select-Object -Unique | Where-Object { -not (Test-Model $_ $S.Dir) })
    foreach ($turn in 0, 1, 2) { foreach ($id in $todo) { if ((Get-Turn $id $Ticked $todo) -eq $turn) { Add-FileRow $id ([bool]$have[$id]) } } }   # in the worker's order
    $S.Steps.models.Detail.Text = if ($S.Files.Count) { Format-Count $S.Files.Count 'file' } else { 'nothing to get' }
    Set-Shown $W.SignIn ($S.SignIns.Count -gt 0)
    $many = $S.SignIns.Count -gt 1
    $W.SignInTitle.Text = if ($many) { "$($S.SignIns.Count) files need a click from you" } else { 'One file needs a click from you' }
    $W.SignInText.Text = "The website Civitai gives $(if ($many) { 'them' } else { 'it' }) only to people with an account. Setup never asks for your password. " +
        "Do this now or later: the rest installs meanwhile. Or skip it: everything else works without."
    $S.NeedsUser = ''
    $W.Stage.Text = 'Starting...'
    $W.InstallTitle.Text = if ($S.InstalledNow) { 'Updating ComfyAvatar' } else { 'Installing ComfyAvatar' }
    Update-Progress
}

function Get-Turn([string]$Id, [string[]]$Ticked, [string[]]$Todo) {
    # When the worker comes to this file. The rule of install.py's turn_of: the files that need the user wait for nobody.
    if ($Catalog.files.$Id.login) { return 1 }
    $users = @($Catalog.packs | Where-Object { $Ticked -contains $_.id -and $_.files -contains $Id })
    if (@($users | Where-Object { -not ($_.key -and $Todo -contains $_.key -and $Catalog.files.($_.key).login) }).Count) { 0 } else { 2 }
}

function Add-FileRow([string]$Id, [bool]$Have) {
    $f = $Catalog.files.$Id
    $row = New-Row 'FileRow' @('Mark', 'Name', 'Detail', 'Bar')
    $row.Name.Text = $f.name
    $row.Name.ToolTip = $f.name
    $row.Size = [double]$f.size
    $row.Download = -not $Have -and -not $f.login
    $row.Weight = if ($row.Download) { $row.Size } else { 0.05 * $row.Size }   # a file that is here is only checked
    $row.Part = [double]0
    $row.State = 'waiting'
    $row.Detail.Text = if ($Have) { 'on this PC' } else { Format-GB $row.Size }
    Set-Mark $row.Mark 'wait'
    $S.Files[$Id] = $row
    Add-Row $S.Steps.models.Under $row
    if ($f.login -and -not $Have) { Add-SignInRow $Id $f }
}

function Add-SignInRow([string]$Id, $File) {
    $row = New-Row 'SignInRow' @('Name', 'Pick', 'StateIcon', 'StateText', 'Bar', 'Open', 'Skip', 'Elsewhere')
    $row.Name.Text = $File.name
    $row.Name.ToolTip = $File.name
    Set-Words $row.Pick "$($File.pick)"
    Set-Mark $row.StateIcon 'info'
    $row.StateText.Text = "Not downloaded yet, $(Format-GB $File.size)."
    $row.State = 'open'
    $row.Size = [double]$File.size
    foreach ($b in @($row.Open, $row.Skip, $row.Elsewhere)) { $b.Tag = $Id }
    [Windows.Automation.AutomationProperties]::SetName($row.Open, "Open the page of $($File.name)")
    [Windows.Automation.AutomationProperties]::SetName($row.Skip, "Skip $($File.name)")
    $row.Open.add_Click({ Open-SignInPage $this.Tag })
    $row.Skip.add_Click({ Skip-SignIn $this.Tag })
    [Windows.Automation.AutomationProperties]::SetName($row.Elsewhere, "I saved $($File.name) somewhere else")
    $row.Elsewhere.add_Click({ Find-SignInFile $this.Tag })
    $S.SignIns[$Id] = $row
    Add-Row $W.SignInRows $row
}

function Open-SignInPage([string]$Id) {
    $row = $S.SignIns[$Id]
    $row.Opened = $true
    Open-Page $Catalog.files.$Id.page
    Set-SignIn $Id 'info' 'Waiting for your download...'
}

function Set-SignIn([string]$Id, [string]$Kind, [string]$Text) {
    $row = $S.SignIns[$Id]
    Set-Mark $row.StateIcon $Kind
    if ($row.StateText.Text -ne $Text) { $row.StateText.Text = $Text }
}

function Skip-SignIn([string]$Id) {
    $row = $S.SignIns[$Id]
    $row.State = 'skip'
    $row.Skip.IsEnabled = $false
    Set-Shown $row.Bar $false
    $row.Elsewhere.IsEnabled = $false
    Set-SignIn $Id 'skip' 'Skipped. Run setup again whenever you want it.'
    if ($S.FileNow -eq $Id) { Send-Answer 'skip' }
}

function Send-Answer([string]$Text) {
    # To the worker, which is waiting for a sign-in file now: skip, or the folder the file is in.
    $S.NeedsUser = ''
    [IO.File]::WriteAllText($S.SkipFile, $Text, (New-Object Text.UTF8Encoding $false))
}

function Find-SignInFile([string]$Id) {
    # The user points at the file where the browser put it. The worker still checks it like any other.
    $f = $Catalog.files.$Id
    $d = New-Object Microsoft.Win32.OpenFileDialog
    $d.Title = "Choose the file $($f.name)"
    $d.Filter = "Model files|*$([IO.Path]::GetExtension($f.name))"
    if (-not $d.ShowDialog($Window)) { return }
    Use-SignInFile $Id $d.FileName
}

function Use-SignInFile([string]$Id, [string]$Path) {
    $f = $Catalog.files.$Id
    $row = $S.SignIns[$Id]
    $stem = [IO.Path]::GetFileNameWithoutExtension($f.name)
    if (-not (Split-Path $Path -Leaf).StartsWith($stem) -or (Get-Item -LiteralPath $Path).Length -ne [int64]$f.size) {
        Set-SignIn $Id 'warn' "$(Split-Path $Path -Leaf) is another file, or not complete. Setup needs $($f.name), $(Format-GB $f.size)."
        return
    }
    $row.From = Split-Path $Path
    Set-SignIn $Id 'good' "Found in $($row.From). Setup takes it from there."
    if ($S.FileNow -eq $Id) { Send-Answer $row.From }
}

function Read-WorkerLine([string]$Line) {
    if (-not $Line.StartsWith('::event ')) {
        if ($Line -match '^\s*(stopped:|error:|ERROR:)\s*(.+)$') { $S.LastError = $Matches[2] }
        Write-Output2 $Line
        return
    }
    try { $e = $Line.Substring(8) | ConvertFrom-Json } catch { Write-Output2 $Line; return }
    switch ($e.event) {
        'step' { Enter-Step $e.id }
        'note' { if ($e.warn) { $S.Warnings += $e.text } elseif ($S.StepNow -eq 'comfy') { $W.Stage.Text = $e.text } }
        'files' { foreach ($f in $e.files) { if (-not $S.Files.Contains($f.id) -and $Catalog.files.($f.id)) { Add-FileRow $f.id $false } } }
        'file' { Set-File $e.id $e.state }
        'progress' { Move-File $e.id $e.phase ([double]$e.done) ([double]$e.size) ([double]$e.rate) }
        'waiting' { if ($S.Files.Contains($e.id)) { $S.Files[$e.id].Detail.Text = 'connection lost, trying again'; $S.Rate = [double]0; Write-Output2 "  $($e.text); trying again" } }
        'signin' { Wait-SignIn $e.id }
        'wrong' { if ($S.SignIns.Contains($e.id)) { Set-SignIn $e.id 'warn' "$($e.name) arrived, but that is another file. Setup needs $($e.wants)." } }
        'problem' { $S.Problem = $e.text }
        'failed' { if (-not $S.Problem) { $S.Problem = $e.text } }
    }
    Update-Progress
}

function Enter-Step([string]$Id) {
    foreach ($key in $S.Steps.Keys) {
        $row = $S.Steps[$key]
        if ($key -eq $Id) { break }
        Close-Step $row
    }
    $S.StepNow = $Id
    if (-not $S.Steps.Contains($Id)) { return }
    $row = $S.Steps[$Id]
    Set-Shown $row.Spin $true
    Set-Shown $row.Mark $false
    $row.Name.FontWeight = 'SemiBold'
    $W.Stage.Text = $row.Title
}

function Close-Step($Row) {
    $Row.Part = 1
    Set-Shown $Row.Spin $false
    Set-Shown $Row.Mark $true
    Set-Mark $Row.Mark 'good'
    $Row.Name.FontWeight = 'Normal'
    if (-not $Row.Under.Children.Count) { $Row.Detail.Text = '' }
}

function Set-File([string]$Id, [string]$State) {
    if (-not $S.Files.Contains($Id)) { return }
    $row = $S.Files[$Id]
    $row.State = $State
    if ($S.NeedsUser -eq $Id) { $S.NeedsUser = '' }
    Set-Shown $row.Bar ($State -eq 'active')
    if ($State -eq 'active') {
        $S.FileNow = $Id
        $S.Rate = [double]0
        $row.Bar.Value = $row.Part
        Set-Mark $row.Mark 'get'
        $row.Name.SetResourceReference([Windows.Controls.TextBlock]::ForegroundProperty, 'Text')
        $W.Stage.Text = "Getting $($row.Name.Text)"
        return
    }
    $row.Name.SetResourceReference([Windows.Controls.TextBlock]::ForegroundProperty, 'Text2')
    $S.FileNow = ''
    $row.Part = 1
    $out = $State -eq 'skipped' -or $State -eq 'idle'
    Set-Mark $row.Mark $(if ($out) { 'skip' } else { 'good' })
    $S.Steps.models.Detail.Text = "$(@($S.Files.Values | Where-Object { $_.State -ne 'waiting' }).Count) of $(Format-Count $S.Files.Count 'file')"
    $row.Detail.Text = switch ($State) { 'reused' { 'was on this PC' } 'skipped' { 'skipped' } 'idle' { 'not needed without the skipped file' } default { Format-GB $row.Size } }
    if ($S.SignIns.Contains($Id)) {
        $S.SignIns[$Id].State = $State
        Set-Shown $S.SignIns[$Id].Root $false
        if (-not @($S.SignIns.Values | Where-Object { $_.Root.Visibility -eq 'Visible' }).Count) { Set-Shown $W.SignIn $false }
    }
}

function Move-File([string]$Id, [string]$Phase, [double]$Done, [double]$Size, [double]$Rate) {
    if (-not $S.Files.Contains($Id) -or $Size -le 0) { return }
    $row = $S.Files[$Id]
    $row.Part = [math]::Min(1.0, $Done / $Size)
    $row.Bar.Value = $row.Part
    Set-Shown $row.Bar $true
    if ($Phase -eq 'check') { $row.Detail.Text = 'checking, {0:P0}' -f $row.Part; $S.Rate = [double]0 }
    else { $row.Detail.Text = "$(Format-GB $Done) of $(Format-GB $Size)"; $S.Rate = $Rate }
}

function Wait-SignIn([string]$Id) {
    # The worker has come to this file and it is not in the Downloads folder yet.
    if (-not $S.SignIns.Contains($Id)) { return }
    $row = $S.SignIns[$Id]
    $W.Stage.Text = "Waiting for you: download $($Catalog.files.$Id.name) as shown below, or click Skip"
    Set-Shown $S.Files[$Id].Bar $false
    $S.Files[$Id].Detail.Text = 'waiting for you'
    if ($row.State -eq 'skip') { Send-Answer 'skip'; return }
    if ($row.From) { Send-Answer $row.From; return }
    $S.NeedsUser = $Id
    if (-not $Window.IsActive) { [Media.SystemSounds]::Exclamation.Play() }   # the line in the taskbar turns yellow too
    $W.PageInstall.ScrollToTop()
    if (-not $row.Opened) { Open-SignInPage $Id }
}

function Watch-Downloads {
    # What the Downloads folder says about the files the user fetches: there, on the way, or not yet.
    $waiting = @($S.SignIns.Keys | Where-Object { $S.SignIns[$_].State -eq 'open' })
    if (-not $waiting -or -not $S.Downloads) { return }
    try { $files = @((New-Object IO.DirectoryInfo $S.Downloads).GetFiles()) } catch { return }
    $coming = [double]0
    foreach ($f in $files) { if ($f.Extension -match '^\.(crdownload|part|partial|download|opdownload)$' -and $f.LastWriteTime -gt $S.Began) { $coming += $f.Length } }
    foreach ($id in $waiting) {
        $row = $S.SignIns[$id]
        if ($row.From) { continue }
        $name = $Catalog.files.$id.name
        $stem = [IO.Path]::GetFileNameWithoutExtension($name)
        $there = @($files | Where-Object { $_.Length -eq $row.Size -and $_.Name.StartsWith($stem) -and $_.Extension -eq [IO.Path]::GetExtension($name) }).Count
        Set-Shown $row.Bar ($row.Opened -and $coming -gt 0 -and -not $there -and $waiting.Count -eq 1)
        if ($there) { Set-SignIn $id 'good' 'In your Downloads folder. Setup takes it from there.' }
        elseif ($row.Opened -and $coming -gt 0) {
            $row.Bar.Value = [math]::Min(1.0, $coming / $row.Size)
            Set-SignIn $id 'get' $(if ($waiting.Count -eq 1) { "Arriving: $(Format-GB $coming) of $(Format-GB $row.Size)" } else { 'A download is arriving...' })
        }
    }
}

function Watch-Torch {
    # uv gives no figures while it fetches PyTorch: the space it takes on the drive tells how far it is.
    if ($S.StepNow -ne 'comfy' -or $S.ComfyReady) { return }
    $taken = $S.FreeAtStart - (Get-FreeBytes $App)
    $row = $S.Steps.comfy
    $row.Part = [math]::Max($row.Part, [math]::Min(0.95, $taken / $row.Weight))
    if ($taken -gt 0.1 * $GB) { $row.Detail.Text = "$(Format-GB ([math]::Min($taken, $row.Weight))) of about $(Format-GB $row.Weight)" }
    Update-Progress
}

function Update-Progress {
    $all = [double]0; $sum = [double]0; $size = [double]0; $got = [double]0
    foreach ($row in (@($S.Steps.Values) + @($S.Files.Values))) { $all += $row.Weight; $sum += $row.Weight * $row.Part }
    foreach ($row in $S.Files.Values) { if ($row.Download -and $row.State -ne 'idle') { $size += $row.Size; $got += $row.Size * $row.Part } }
    $S.Best = [math]::Max($S.Best, $(if ($all) { $sum / $all } else { 0 }))   # it never runs backwards
    $W.Overall.Value = $S.Best
    $W.Percent.Text = "$([math]::Floor($S.Best * 100))%"
    $speed = if ($S.Rate -gt 0) { ", $(Format-GB $S.Rate)/s" } else { '' }
    $W.Amount.Text = if ($size -gt 0 -and $S.StepNow -eq 'models') { "$(Format-GB $got) of $(Format-GB $size) downloaded$speed" } else { '' }
    $W.TimeLeft.Text = if ($S.Rate -gt 0 -and $S.StepNow -eq 'models') { Format-Left (($size - $got) / $S.Rate) } else { '' }
    $Window.TaskbarItemInfo.ProgressState = if ($S.NeedsUser) { 'Paused' } else { 'Normal' }
    $Window.TaskbarItemInfo.ProgressValue = $S.Best
    $Window.Title = "$(if ($S.NeedsUser) { 'Waiting for you' } else { $W.Percent.Text }) - ComfyAvatar setup"
}

function Complete-Install([int]$Code) {
    if ($S.LogFile) { $S.LogFile.Dispose(); $S.LogFile = $null }
    Remove-Item -LiteralPath $S.SkipFile -ErrorAction SilentlyContinue
    Set-Awake $false
    $S.Outcome = if ($S.Stopping) { 'stopped' } elseif ($Code -eq 0) { 'done' } else { 'failed' }
    if ($S.CloseAfter) { $S.Phase = 'finish'; $Window.Close(); return }
    if ($Code -eq 0) { foreach ($row in $S.Steps.Values) { Close-Step $row } }
    Show-End
    Start-Scan
    if (-not $Window.IsActive -and $S.Outcome -ne 'stopped') { [Media.SystemSounds]::Asterisk.Play() }
}

# ---- finish ------------------------------------------------------------------------------------------

function Show-End {
    $S.Phase = 'finish'
    $S.GuidePicked = $false
    Update-GuideState
    $S.Stopping = $false
    $ok = $S.Outcome -eq 'done'
    $state = Get-PackState $S.Dir
    $ready = @($S.Ticked | Where-Object { $state[$_] -eq 0 })
    $left = @($S.Ticked | Where-Object { $state[$_] -ne 0 })
    $S.Baseline = @($Catalog.packs | Where-Object { $state[$_.id] -eq 0 } | ForEach-Object { $_.id })
    $W.EndRows.Children.Clear()
    if ($ok) {
        Set-Mark $W.EndIcon $(if ($left) { 'warn' } else { 'done' })
        $W.EndTitle.Text = if ($left) { "ComfyAvatar is installed, except for $(Format-Count $left.Count 'model set')" } else { 'ComfyAvatar is installed' }
        Set-Words $W.EndText $(if ($W.Shortcut.IsChecked) { 'Next time, open it with the ComfyAvatar shortcut on your desktop.' } else { 'Next time, open it with ComfyAvatar.cmd in its folder.' })
        Add-Summary 'good' 'ComfyUI' $S.Dir
        foreach ($text in $S.Warnings) { Add-Summary 'warn' $text '' }
        foreach ($id in $S.Ticked) {
            $pack = $Catalog.packs | Where-Object { $_.id -eq $id }
            if ($ready -contains $id) {
                $flow = if ($pack.workflow) { "In ComfyUI, its workflow is in the list of workflows (W key) as ComfyAvatar-$([IO.Path]::GetFileNameWithoutExtension($pack.workflow))." }
                Add-Summary 'good' $pack.title "$flow"
            } else {
                $names = @($pack.files | Where-Object { -not (Test-Model $_ $S.Dir) -and $Catalog.files.$_.login } | ForEach-Object { $Catalog.files.$_.name })
                Add-Summary 'skip' $pack.title $(if ($names) { "Not finished: $($names -join ' and ') was skipped. Download it from its page, then run setup again: it looks in your Downloads folder first." } else { 'Not finished. Run setup again to get the rest.' })
            }
        }
        foreach ($pair in @(@('stills', 'moss', 'picture'), @('video-small', 'video', 'video'))) {
            if ($state[$pair[0]] -eq 0 -and $state[$pair[1]] -eq 0) { Add-Summary 'info' "Two $($pair[2]) models are installed" 'Choose which one is used under Models in use, now or at any time.' }
        }
    } elseif ($S.Outcome -eq 'stopped') {
        Set-Mark $W.EndIcon 'info'
        $W.EndTitle.Text = 'Setup was stopped'
        Set-Words $W.EndText 'What has arrived is kept. Continue goes on from there, now or another day.'
    } else {
        Set-Mark $W.EndIcon 'bad'
        $W.EndTitle.Text = 'Setup could not finish'
        $why = if ($S.Problem -and $S.Problem -notmatch 'The lines above say why') { $S.Problem } elseif ($S.LastError) { $S.LastError } elseif ($S.Problem) { $S.Problem.Replace('The lines above say why.', 'The last lines of the details are below.') } else { 'The installer ended without saying why.' }
        $why = $why -replace '\s*Run the installer again.*$', ''   # the button below does
        $why = $why.Substring(0, 1).ToUpper() + $why.Substring(1)
        $advice = Get-Advice $why
        Set-Words $W.EndText "$advice`nNothing is lost: Try again goes on from where it stopped.$(if ($advice -ne $why) { "`n`nWhat the installer said: $why" })"
        $W.EndLog.Text = (@($S.Lines) | Select-Object -Last 14) -join "`r`n"
        $W.EndLog.ScrollToEnd()
    }
    Set-Shown $W.EndList $ok
    Set-Shown $W.EndLog ($S.Outcome -eq 'failed')
    $S.CanTest = $ok -and @('stills', 'moss' | Where-Object { $state[$_] -eq 0 }).Count -gt 0
    $Window.Title = 'ComfyAvatar setup'
    $Window.TaskbarItemInfo.ProgressState = if ($S.Outcome -eq 'failed') { 'Error' } else { 'None' }
    $W.PageFinish.ScrollToTop()
    Show-Page 'finish'
    if ($W.First.IsVisible) { [void]$W.First.Focus() }
}

function Add-Summary([string]$Kind, [string]$Name, [string]$Detail) {
    $row = New-Row 'SummaryRow' @('Mark', 'Name', 'Detail')
    Set-Mark $row.Mark $Kind
    $row.Name.Text = $Name
    Set-Words $row.Detail $Detail
    Add-Row $W.EndRows $row
}

# ---- models in use -------------------------------------------------------------------------------
# comfyavatar\models.py knows what can be chosen and writes the choice down; here it is only drawn.

function Update-UseData {
    # Read the choices again when the page is opened or come back to, unless there are changes to save.
    if ($S.Start.Preview -or $S.UseSaving -or (Get-UseChanges)) { return }
    if (-not $S.UseTime -or ((Get-Date) - $S.UseTime).TotalSeconds -gt 2) { $S.UseWanted = $true }   # Watch-Work starts it once nothing else runs
    if (-not $S.Use) { Show-Use }
}

function Invoke-Use([string[]]$Changes) {
    # Ask for the choices, or save changes to them. Either way the answer is the choices as they are then.
    if ($S.Job) { return }
    $S.UseWanted = $false
    $S.UseTime = Get-Date
    $comfy = Get-ConfiguredComfy
    $S.UseReady = [bool]($comfy -and $comfy.Python)
    if (-not $S.UseReady) { $S.Use = $null; $S.UseText = ''; Show-Use; return }
    $S.UseSaving = [bool]$Changes
    $S.UseAnswer = ''
    $S.UseError = ''
    $what = if ($Changes) { @('set') + $Changes } else { @('show') }
    Start-Beside $comfy.Python (@('-X', 'utf8', '-m', 'comfyavatar.models') + $what) { param($line)
        if ($line.StartsWith('{')) { $S.UseAnswer = $line } elseif ($line.Trim()) { $S.UseError = $line.Trim() -replace '^stopped:\s*', '' }
    } { param($code) Complete-Use $code }
    Update-Foot
}

function Complete-Use([int]$Code) {
    $saved = $S.UseSaving
    $S.UseSaving = $false
    $ok = $Code -eq 0 -and $S.UseAnswer
    if ($saved) {
        $W.UseNoteText.Text = if ($ok) { 'Saved. Pictures, clips and batches made from now on use this.' } else { "Not saved: $($S.UseError)" }
        $W.UseNote.SetResourceReference([Windows.Controls.Border]::BackgroundProperty, $(if ($ok) { 'AccentSoft' } else { 'DangerSoft' }))
        Set-Shown $W.UseNote $true
        $W.PageUse.ScrollToTop()
    }
    if ($ok -and ($saved -or $S.UseAnswer -cne $S.UseText)) {
        $S.UseText = $S.UseAnswer
        $S.Use = $S.UseAnswer | ConvertFrom-Json
        Show-Use
    } elseif (-not $S.Use) { Show-Use }
    $close = $S.CloseSaved -and $ok
    $S.CloseSaved = $false
    Update-Foot
    if ($close) { $Window.Close() }
}

function Show-Use {
    # Draw the choices as they are saved.
    $W.UseRoles.Children.Clear()
    $S.UseRows = [ordered]@{}
    Set-Shown $W.UseBar (-not $S.Use -and -not $S.UseError -and $S.UseReady -ne $false -and $S.Phase -ne 'install')
    $empty = if ($S.Use) { '' } elseif ($S.UseReady -eq $false) { 'Install ComfyAvatar first. Then you choose here what it works with.' }
             elseif ($S.UseError) { "The models could not be read: $($S.UseError)" } elseif ($S.Phase -eq 'install') { 'You can choose here once the installation is done.' }
    Set-Words $W.UseEmpty "$empty"
    if (-not $S.Use) { return }
    $S.Filling = $true
    foreach ($role in $S.Use.roles) {
        $group = New-Row 'RoleGroup' @('Name', 'About', 'Rows')
        $group.Name.Text = $role.title
        $group.About.Text = $role.text
        foreach ($p in $role.profiles) { Add-UseRow $group $role $p }
        [void]$W.UseRoles.Children.Add($group.Root)
    }
    $S.Filling = $false
    Update-Use
}

function Add-UseRow($Group, $Role, $Model) {
    $key = "$($Role.id)/$($Model.id)"
    $row = New-Row $(if ($Role.profile) { 'UseRow' } else { 'UseRowPlain' }) @('Pick', 'Name', 'About', 'State', 'StateIcon', 'StateText', 'Change', 'Slots', 'SlotRows', 'Numbers', 'Steps', 'Cfg', 'Standard')
    $row.Role = $Role
    $row.Model = $Model
    $row.Lists = @{}
    $row.Name.Text = $Model.title
    Set-Words $row.About "$($Model.text)"
    $changed = { if (-not $S.Filling) { $S.AskSave = $false; Update-Use } }
    if ($row.Pick) {
        $row.Pick.GroupName = "use-$($Role.id)"
        $row.Pick.IsChecked = $Role.profile -eq $Model.id
        [Windows.Automation.AutomationProperties]::SetName($row.Pick, "$($Role.title): $($Model.title)")
        $row.Pick.add_Checked($changed)
    }
    foreach ($slot in $Model.slots) {
        $one = New-Row 'SlotRow' @('Name', 'Files')
        $one.Name.Text = $slot.label
        [Windows.Automation.AutomationProperties]::SetName($one.Files, "$($Model.title): $($slot.label)")
        if (-not $slot.present) { Add-FileChoice $one.Files $slot.file 'not on this PC' $true }
        foreach ($o in $slot.options) { Add-FileChoice $one.Files $o.name "$(Format-GB $o.size)$(if (-not $o.known) { ', kind not recognised' })" ($o.name -ceq $slot.file) }
        $one.Files.add_SelectionChanged($changed)
        $row.Lists[$slot.key] = $one.Files
        [void]$row.SlotRows.Children.Add($one.Root)
    }
    $row.Steps.Text = "$($Model.settings.steps)"
    $row.Cfg.Text = "$($Model.settings.cfg)"
    Set-Shown $row.Numbers ($null -ne $Model.settings.steps)
    [Windows.Automation.AutomationProperties]::SetName($row.Steps, "$($Model.title): steps")
    [Windows.Automation.AutomationProperties]::SetName($row.Cfg, "$($Model.title): guidance, CFG")
    $row.Steps.add_TextChanged($changed)
    $row.Cfg.add_TextChanged($changed)
    foreach ($b in @($row.Change, $row.Standard)) { $b.Tag = $key }
    [Windows.Automation.AutomationProperties]::SetName($row.Change, "Change the files of $($Model.title)")
    [Windows.Automation.AutomationProperties]::SetName($row.Standard, "Back to the standard files of $($Model.title)")
    $row.Change.add_Click({ $S.UseOpen[$this.Tag] = -not $S.UseOpen[$this.Tag]; Update-Use })
    $row.Standard.add_Click({ Reset-UseRow $this.Tag })
    $S.UseRows[$key] = $row
    Add-Row $Group.Rows $row
}

function Add-FileChoice($List, [string]$File, [string]$Note, [bool]$Selected) {
    $item = New-Object Windows.Controls.ComboBoxItem
    $item.Content = "$File   ($Note)"
    $item.Tag = $File
    [void]$List.Items.Add($item)
    if ($Selected) { $List.SelectedItem = $item }
}

function Reset-UseRow([string]$Key) {
    # The standard files and numbers in the boxes; Save writes them.
    $row = $S.UseRows[$Key]
    $S.Filling = $true
    foreach ($slot in $row.Model.slots) {
        $list = $row.Lists[$slot.key]
        $item = @($list.Items | Where-Object { $_.Tag -ceq $slot.standard })[0]
        if ($item) { $list.SelectedItem = $item } else { Add-FileChoice $list $slot.standard 'not on this PC' $true }
    }
    if ($null -ne $row.Model.settings.steps) { $row.Steps.Text = "$($row.Model.standard_settings.steps)"; $row.Cfg.Text = "$($row.Model.standard_settings.cfg)" }
    $S.Filling = $false
    $S.AskSave = $false
    Update-Use
}

function Get-UseChanges {
    # What differs from what is saved, the way comfyavatar\models.py takes it: role/model/key=value, then role=model.
    foreach ($key in @($S.UseRows.Keys)) {
        $row = $S.UseRows[$key]
        foreach ($slot in $row.Model.slots) {
            $file = [string]$row.Lists[$slot.key].SelectedItem.Tag
            if ($file -and $file -cne $slot.file) { "$key/$($slot.key)=$file" }
        }
        if ($null -eq $row.Model.settings.steps) { continue }
        foreach ($pair in @(@('steps', $row.Steps), @('cfg', $row.Cfg))) {
            $text = $pair[1].Text.Trim().Replace(',', '.')
            if ($text -ne "$($row.Model.settings.($pair[0]))") { "$key/$($pair[0])=$(if ($text) { $text } else { '?' })" }
        }
    }
    foreach ($row in @($S.UseRows.Values)) { if ($row.Pick -and $row.Pick.IsChecked -and $row.Role.profile -ne $row.Model.id) { "$($row.Role.id)=$($row.Model.id)" } }
}

function Update-Use {
    # What each line says and allows, with the files picked right now.
    foreach ($key in @($S.UseRows.Keys)) {
        $row = $S.UseRows[$key]
        $gone = @()
        $own = $false
        foreach ($slot in $row.Model.slots) {
            $file = $row.Lists[$slot.key].SelectedItem.Tag
            if (@($slot.options | ForEach-Object { $_.name }) -cnotcontains $file) { $gone += $file }
            if ($file -cne $slot.standard) { $own = $true }
            $row.Lists[$slot.key].ToolTip = $file
        }
        $used = -not $row.Pick -or $row.Pick.IsChecked
        if ($row.Pick) { $row.Pick.IsEnabled = $used -or -not $gone }
        $get = if ($row.Model.pack) { "To get it, tick `"$($row.Model.pack)`" under Choose." } else { 'Put its files in ComfyUI''s models folder.' }
        if ($gone -and $used -and $gone.Count -lt @($row.Model.slots).Count) { $kind = 'warn'; $text = "Not on this PC: $($gone -join ', '). $get Or choose another file." }
        elseif ($gone) { $kind = 'info'; $text = "Not installed. $get" }
        elseif ($own) { $kind = 'info'; $text = 'With files you chose yourself.' }
        else { $text = '' }
        Set-Shown $row.State ($text -ne '')
        if ($text) { Set-Mark $row.StateIcon $kind; $row.StateText.Text = $text }
        $choice = @($row.Model.slots | Where-Object { @($_.options).Count }).Count -gt 0
        $open = $choice -and [bool]$S.UseOpen[$key]
        Set-Shown $row.Change $choice
        Set-Shown $row.Slots $open
        Set-Shown $row.Standard ($own -or "$($row.Model.settings.steps)/$($row.Model.settings.cfg)" -ne "$($row.Model.standard_settings.steps)/$($row.Model.standard_settings.cfg)")
        $row.Change.Content = if ($open) { 'Hide its files' } else { 'Change its files' }
    }
    if ($S.Page -eq 'use') { Update-Foot }
}

# ---- models on this PC ---------------------------------------------------------------------------

function Update-Models {
    $W.ModelsLead.Text = 'Every model file setup found, and the folder it is in. To uninstall one, choose Show in folder and delete the file there. Each line says which model sets need the file.'
    if ($S.ListShown -eq $S.ScanTime) { return }
    $S.ListShown = $S.ScanTime
    $W.ModelGroups.Children.Clear()
    $empty = if ($S.Scan) { '' } elseif ($S.ScanError) { "The search stopped: $($S.ScanError)" } elseif (-not $S.Found) { 'No model files were found in ComfyUI folders on this PC. The ones setup downloads will be listed here.' }
    Set-Words $W.ModelsEmpty "$empty"
    $folders = @($S.Found | ForEach-Object { $_.Folder } | Select-Object -Unique)
    foreach ($folder in $folders) {
        $models = @($S.Found | Where-Object { $_.Folder -eq $folder } | Sort-Object @{ Expression = { $_.Kind -ne 'pack' } }, @{ Expression = { $_.Bytes }; Descending = $true })
        $group = New-Row 'ModelGroup' @('Name', 'Total', 'Rows')
        $group.Name.Text = $folder
        $group.Name.ToolTip = $folder
        $group.Total.Text = "$(Format-Count $models.Count 'file'), $(Format-GB (($models | Measure-Object Bytes -Sum).Sum))"
        foreach ($m in $models) {
            $row = New-Row 'ModelRow' @('Name', 'Detail', 'Size', 'Show')
            $row.Name.Text = $m.Path.Substring($folder.Length).TrimStart('\')
            $row.Name.ToolTip = $m.Path
            $row.Detail.Text = (Get-ModelNote $m).Replace('. To free', "`nTo free")
            $row.Size.Text = Format-GB $m.Bytes
            $row.Show.Tag = $m.Path
            $row.Show.add_Click({ if (Test-Path -LiteralPath $this.Tag) { Show-InFolder $this.Tag } else { Start-Scan } })
            [Windows.Automation.AutomationProperties]::SetName($row.Show, "Show $($m.Name) in its folder")
            Add-Row $group.Rows $row
        }
        Add-Row $W.ModelGroups $group
    }
    Update-Foot
}

function Update-Settings {
    # A model set whose files the user deleted must leave config.local.json too, or ComfyAvatar goes on asking for it.
    if ($S.Job -or $S.Scan -or -not $S.Dir -or -not (Test-Path -LiteralPath (Join-Path $App 'config.local.json'))) { return }
    # Only for the ComfyUI the settings name: another folder typed on the Choose page counts once Install is clicked.
    $comfy = Get-ConfiguredComfy
    $same = $comfy -and $comfy.Python -and $comfy.Dir -eq $S.Dir
    $state = Get-PackState $S.Dir
    $now = @($Catalog.packs | Where-Object { $same -and $state[$_.id] -eq 0 } | ForEach-Object { $_.id })
    $gone = @($S.Baseline | Where-Object { $now -notcontains $_ })
    $S.Baseline = $now
    if (-not $same -or -not $gone) { return }
    $S.Gone = @($Catalog.packs | Where-Object { $gone -contains $_.id } | ForEach-Object { $_.title }) -join ', '
    Start-Beside $comfy.Python @('-X', 'utf8', '-m', 'comfyavatar.install', 'config', '--comfy-dir', $comfy.Dir, '--python', $comfy.Python) { param($line)
        if ($line -match 'not complete any more: (.+)$') { $S.Gone += ". From now on $($Matches[1].Trim())" }
    } { param($code)
        $S.UseTime = $null   # the page Models in use has to be read again
        $W.ModelsNoteText.Text = if ($code -eq 0) { "No longer installed: $($S.Gone). The settings are updated." } else { "No longer installed: $($S.Gone). The settings could not be updated: run Install once." }
        Set-Shown $W.ModelsNote $true
        Update-Foot
    }
}

# ---- the window ------------------------------------------------------------------------------------

function Watch-Work {
    # Every 100 ms: the worker's lines, the search's result; the slower looks at the drive every two seconds.
    Read-Job
    if ($S.Scan) { Read-Scan; if (-not $S.Scan) { Update-Settings } }
    if ($S.UseWanted -and -not $S.Job -and $S.Page -eq 'use') { Invoke-Use }
    if ($S.DirTyped -and ((Get-Date) - $S.DirTyped).TotalMilliseconds -gt 350) {
        $S.DirTyped = $null
        $was = $S.Dir
        Update-Choose
        if ($S.Dir -and $S.Dir -ne $was) { Start-Scan }
    }
    if ($S.Phase -eq 'install' -and ((Get-Date) - $S.Looked).TotalSeconds -ge 2) {
        $S.Looked = Get-Date
        Watch-Downloads
        Watch-Torch
        if ($S.Page -eq 'guide') { Update-Guide }
    }
}

function Set-WindowsDetails([string]$Theme) {
    # A dark title bar for the dark window, and an entry of its own in the taskbar instead of PowerShell's.
    try {
        $native = Add-Type -PassThru -Namespace ComfyAvatar -Name Native -MemberDefinition @'
[DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);
[DllImport("shell32.dll", CharSet = CharSet.Unicode)] public static extern int SetCurrentProcessExplicitAppUserModelID(string id);
[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);
'@
        $S.Native = $native
        [void]$native::SetCurrentProcessExplicitAppUserModelID('ComfyAvatar.Setup')
        if ($Theme -eq 'dark') {
            $on = 1
            $handle = (New-Object Windows.Interop.WindowInteropHelper $Window).EnsureHandle()
            [void]$native::DwmSetWindowAttribute($handle, 20, [ref]$on, 4)
        }
    } catch { Write-Log "window details: $($_.Exception.Message)" }   # only looks: the window works without
}

function New-SetupWindow($Start) {
    $reader = [Xml.XmlReader]::Create((Join-Path $PSScriptRoot 'window.xaml'))
    try { $script:Window = [Windows.Markup.XamlReader]::Load($reader) } finally { $reader.Close() }
    $script:W = @{}
    foreach ($m in [regex]::Matches([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'window.xaml')), 'x:Name="(\w+)"')) {
        $part = $Window.FindName($m.Groups[1].Value)
        if ($part) { $W[$m.Groups[1].Value] = $part }
    }
    $script:S = @{ Start = $Start; Phase = 'choose'; Page = 'choose'; Dir = ''; Found = @(); Folders = @(); Extra = @($Start.Reuse | Where-Object { $_ }); Reuse = @()
                   Lines = New-Object Collections.Generic.List[string]; SkipFile = (Join-Path $Runtime "skip-$PID"); Downloads = (Get-DownloadsFolder)
                   UseRows = [ordered]@{}; UseOpen = @{}; UseText = ''; GuideOpen = ''; ReadyPacks = @(); LeftOut = @(); Online = $true; Settings = @{}
                   Looked = (Get-Date); Began = (Get-Date); ScanTime = [datetime]::MinValue; Steps = [ordered]@{}; Files = [ordered]@{}; SignIns = [ordered]@{} }
    Set-Theme $(if ($Start.Theme) { $Start.Theme } else { Get-WindowsTheme })
    $icon = [Windows.Media.Imaging.BitmapDecoder]::Create((New-Object Uri (Join-Path $PSScriptRoot 'comfyavatar.ico')), 'None', 'OnLoad')
    $Window.Icon = $icon.Frames[0]
    $W.Logo.Source = @($icon.Frames | Sort-Object PixelWidth | Where-Object { $_.PixelWidth -ge 56 })[0]
    $area = [Windows.SystemParameters]::WorkArea
    $Window.Width = [math]::Min($Window.Width, $area.Width - 40)
    $Window.Height = [math]::Min([math]::Max($Window.Height, [math]::Min(800.0, $area.Height * 0.8)), $area.Height - 24)
    $W.PcGpu.Text = if ($Start.Gpu) { "$($Start.Gpu.Name -replace '^NVIDIA (GeForce )?', ''), $($Start.Gpu.VramGB) GB" } else { 'No NVIDIA graphics card' }
    $W.PcMemory.Text = "$($Start.RamGB) GB memory"
    $W.PcDisk.Text = "$(Format-GB (Get-FreeBytes $App)) free on $([IO.Path]::GetPathRoot($App).TrimEnd('\'))"

    Initialize-Choose
    Initialize-Guide
    foreach ($radio in @($W.ComfyNew, $W.ComfyHave)) { $radio.add_Checked({ if (-not $S.Filling) { Update-Choose; if ($S.Dir) { Start-Scan } } }) }
    $W.HaveDir.add_TextChanged({ if (-not $S.Filling) { $S.DirTyped = Get-Date } })
    $W.Browse.add_Click({
        $d = New-Object Microsoft.Win32.OpenFileDialog
        $d.Title = "Choose the main.py in your ComfyUI folder"
        $d.Filter = "ComfyUI's main.py|main.py"
        if (Test-Path -LiteralPath "$($W.HaveDir.Text)" -PathType Container) { $d.InitialDirectory = $W.HaveDir.Text }
        if ($d.ShowDialog($Window)) { $W.HaveDir.Text = Split-Path $d.FileName }
    })
    $ticked = { if (-not $S.Filling) { Show-Scanning; Update-Choose } }
    $W.UseFound.add_Checked($ticked)
    $W.UseFound.add_Unchecked($ticked)
    $W.AddFolder.add_Click({
        $d = New-Object Windows.Forms.FolderBrowserDialog
        $d.Description = 'A folder with model files. Setup also looks in the folders inside it.'
        $d.ShowNewFolderButton = $false
        if ($d.ShowDialog() -eq 'OK') {
            $S.Extra = @(@($S.Extra) + $d.SelectedPath | Select-Object -Unique)
            $S.ScanTime = [datetime]::MinValue
            $W.UseFound.IsChecked = $true
            Start-Scan
            Update-Choose
        }
        $d.Dispose()
    })
    $W.LogToggle.add_Click({
        $show = $W.Log.Visibility -ne 'Visible'
        Set-Shown $W.Log $show
        $W.LogToggle.Content = if ($show) { 'Hide details' } else { 'Show details' }
        if ($show) { $W.Log.ScrollToEnd(); [void]$Window.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::Background, [action]{ $W.PageInstall.ScrollToEnd() }) }
    })
    $W.First.add_Click({ Invoke-First })
    $W.Second.add_Click({ Invoke-Second })
    $W.Third.add_Click({ if (Test-Path -LiteralPath "$($S.LogPath)") { Start-Process -FilePath "$env:SystemRoot\System32\notepad.exe" -ArgumentList "`"$($S.LogPath)`"" } })
    $W.NavGuide.Uid = 'guide'; $W.NavChoose.Uid = 'choose'; $W.NavInstall.Uid = 'install'; $W.NavFinish.Uid = 'finish'; $W.NavUse.Uid = 'use'; $W.NavModels.Uid = 'models'
    foreach ($nav in @($W.NavGuide, $W.NavChoose, $W.NavInstall, $W.NavFinish, $W.NavUse, $W.NavModels)) {
        $nav.add_Checked({
            if ($S.Page -eq $this.Uid) { return }   # Show-Page ticked it
            $S.AskSave = $false
            if ($this.Uid -eq 'choose' -and $S.Phase -eq 'finish') { $S.Phase = 'choose'; Update-Choose }
            Show-Page $this.Uid
        })
    }
}

function Show-Setup($Start) {
    # Show the window until the user closes it. Returns the exit code of setup.
    $one = New-Object Threading.Mutex($false, 'Local\ComfyAvatar-window')
    $mine = $true
    if (-not $Start.Preview) {
        try { $mine = $one.WaitOne(0) } catch [Threading.AbandonedMutexException] { }
        if (-not $mine) { [void](New-Object -ComObject WScript.Shell).AppActivate('ComfyAvatar setup'); return 0 }   # it is open already: bring it up
    }
    try {
        New-SetupWindow $Start
        if ($Start.Preview) { . (Join-Path $App 'tests\window_preview.ps1'); return (Write-Preview $Start.Preview) }
        Set-WindowsDetails $(if ($Start.Theme) { $Start.Theme } else { Get-WindowsTheme })
        $Window.Dispatcher.add_UnhandledException({
            # A slip in the window's own code must not take a running download down with it.
            $_.Handled = $true
            Write-Log "window: $($_.Exception.GetBaseException().Message) $($_.Exception.ErrorRecord.ScriptStackTrace)"
        })
        $timer = New-Object Windows.Threading.DispatcherTimer
        $timer.Interval = [TimeSpan]::FromMilliseconds(100)
        $timer.add_Tick({ Watch-Work })
        $Window.add_ContentRendered({ [void]$Window.Activate(); $ready = $null; if ([Threading.EventWaitHandle]::TryOpenExisting('Local\ComfyAvatar-window-ready', [ref]$ready)) { [void]$ready.Set(); $ready.Dispose() } })
        $Window.add_Activated({ if ($S.Page -eq 'models') { Update-Scan } elseif ($S.Page -eq 'use') { Update-UseData } elseif ($S.Page -eq 'guide' -and -not $S.Job) { Update-GuideState; Update-Guide } })   # back from Explorer or the browser
        $Window.add_Closing({
            if ($S.Phase -eq 'install' -and $S.Job) { $_.Cancel = $true; $S.AskStop = $true; $S.CloseAfter = $true; Show-Page 'install'; [void]$W.First.Focus() }
            elseif ($S.Making) { $_.Cancel = $true; $S.AskStop = $true; $S.CloseAfter = $true; Show-Page 'guide'; [void]$W.First.Focus() }
            elseif ($S.UseSaving) { $_.Cancel = $true; $S.CloseSaved = $true }
            elseif (Get-UseChanges) { $_.Cancel = $true; $S.AskSave = $true; Show-Page 'use'; [void]$W.First.Focus() }
        })
        Read-ComfyChoice
        Start-Scan
        Update-Choose
        $S.Baseline = $S.InstalledNow
        Show-Page $Start.Page
        $timer.Start()
        [void]$Window.ShowDialog()
        $timer.Stop()
        Stop-Job2
        if ($S.LogFile) { $S.LogFile.Dispose() }
        Remove-Item -LiteralPath $S.SkipFile -ErrorAction SilentlyContinue
        return $(if ($S.Outcome -eq 'failed') { 1 } else { 0 })
    } finally { if ($mine -and -not $Start.Preview) { try { $one.ReleaseMutex() } catch { } }; $one.Dispose() }
}

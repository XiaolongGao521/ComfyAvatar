# The page Start here of the setup window, and what it starts. window.ps1 draws the rest; install.ps1 loads both.

# ---- start here ------------------------------------------------------------------------------------
# The guide: four steps, one open at a time, and one button at the bottom right that does the open one. What is done is
# read from this PC each time (an installed model, pictures in the folder), so it is right whoever did it.

$GuideSteps = [ordered]@{
    install = @('Install', '')
    first = @('Make your first picture', 'One click. The first picture takes a few minutes, because ComfyUI starts and loads the model.')
    set = @('Make a photoset', 'The same person in different poses and places. Choose a set and how many pictures you want.')
    own = @('Write your own prompt', 'Describe any picture in your own words, on the page of ComfyUI.')
}
$HelpTopics = @(
    @('Setup stopped, or I closed it', 'Nothing is lost. Open this window again and click Install now: it goes on from where it stopped.', '', ''),
    @('A picture failed or looks broken', 'Close games and other programs that use the graphics card, then try again. If it fails again, check the installation: it names every file that is missing.', 'Check the installation', 'check'),
    @('It is very slow', 'The first picture after a start takes the longest. If every picture is slow, the model is large for this graphics card: choose Z-Image-Turbo, the quick one.', 'Models in use', 'use'),
    @('Where are my pictures?', 'Each set has a folder of its own, with an overview sheet of all its pictures.', 'Open the pictures', 'pictures'),
    @('I want other clothes, places or people', 'Every set is a small text file in the sets folder. Copy one, change its words in Notepad, and it appears in the list of step 3. The README explains each line.', 'Open the sets folder', 'sets'),
    @('How do I remove a model, or everything?', 'Models on this PC shows every model and the folder it is in. To remove everything, delete the ComfyAvatar folder and the desktop shortcut. Models you had in another ComfyUI stay there.', 'Models on this PC', 'models'),
    @('I prefer typing commands', 'The text menu does the same, and opens a command window for avatar.py and studio.py.', 'Open the text menu', 'menu')
)

function Invoke-Help([string]$What) {
    switch ($What) {
        'driver' { Open-Page 'https://www.nvidia.com/Download/index.aspx' }
        'space' { Start-Process -FilePath 'ms-settings:storagesense' }
        'network' { Start-Process -FilePath 'ms-settings:network-status' }
        'folder' { Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$App`"" }
        'sets' { Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$(Join-Path $App 'sets')`"" }
        'pictures' { Open-Pictures }
        'choose' { $W.NavChoose.IsChecked = $true }
        'use' { Show-Page 'use' }
        'models' { Show-Page 'models' }
        'menu' { Start-Process -FilePath $PowerShellExe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File $(Format-Arg (Join-Path $PSScriptRoot 'menu.ps1')) -Menu" -WorkingDirectory $App }
        'check' { Start-Check }
    }
}

function Open-Pictures {
    if (-not $S.Sets) { return }
    New-Item -ItemType Directory -Force $S.Sets | Out-Null
    $one = if ($S.GuideOpen -eq 'set' -and $S.SetFolder) { $S.SetFolder } elseif ($S.GuideOpen -eq 'first') { Join-Path $S.Sets 'first-picture' } else { $S.Sets }
    if (-not (Test-Path -LiteralPath $one)) { $one = $S.Sets }
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$one`""
}

function Initialize-Guide {
    $S.GuideSteps = [ordered]@{}
    $n = 0
    foreach ($id in $GuideSteps.Keys) {
        $n++
        $row = New-Row 'GuideStep' @('Dot', 'Num', 'Tick', 'Head', 'Title', 'State', 'Arrow', 'Open', 'About', 'Body')
        $row.Number = $n
        $row.Num.Text = "$n"
        $row.Title.Text = $GuideSteps[$id][0]
        Set-Words $row.About $GuideSteps[$id][1]
        $inside = $W["Body$id"]
        $W.GuideBodies.Children.Remove($inside)
        $row.Body.Child = $inside
        $row.Head.Tag = $id
        $row.Head.add_Click({ $S.GuideOpen = if ($S.GuideOpen -eq $this.Tag) { '' } else { $this.Tag }; $S.GuidePicked = $true; $S.AskStop = $false; Set-Shown $W.GuideNote $false; Update-Guide })
        $S.GuideSteps[$id] = $row
        Add-Row $W.GuideRows $row
    }
    $S.HelpOpen = -1
    $S.Help = @()
    foreach ($topic in $HelpTopics) {
        $row = New-Row 'HelpRow' @('Head', 'Title', 'Arrow', 'Open', 'Answer', 'Do')
        $row.Title.Text = $topic[0]
        $row.Answer.Text = $topic[1]
        $row.Do.Content = $topic[2]
        $row.Do.Tag = $topic[3]
        Set-Shown $row.Do ($topic[2] -ne '')
        $row.Do.add_Click({ Invoke-Help $this.Tag })
        $row.Head.Tag = $S.Help.Count
        $row.Head.add_Click({ $S.HelpOpen = if ($S.HelpOpen -eq $this.Tag) { -1 } else { $this.Tag }; Update-Help })
        $S.Help += $row
        Add-Row $W.HelpRows $row
    }
    Update-Help
    $S.Filling = $true
    foreach ($file in (Get-ChildItem -LiteralPath (Join-Path $App 'sets') -Filter *.json -ErrorAction SilentlyContinue | Sort-Object { $_.BaseName -ne 'day-out' }, BaseName)) {
        if ($file.BaseName -eq 'first-picture' -or $file.BaseName -notmatch '^[\w-]+$') { continue }
        try { $spec = Get-Content -Raw -Encoding UTF8 -LiteralPath $file.FullName | ConvertFrom-Json } catch { continue }   # a set someone is still writing
        $item = New-Object Windows.Controls.ComboBoxItem
        $item.Content = if ($spec.title) { "$($spec.title)" } else { $file.BaseName.Substring(0, 1).ToUpper() + $file.BaseName.Substring(1).Replace('-', ' ') }
        $item.Tag = @{ File = $file.BaseName; Name = $(if ($spec.name) { "$($spec.name)" } else { $file.BaseName }); Count = [int]$spec.count }
        [void]$W.SetPick.Items.Add($item)
    }
    $W.SetPick.SelectedIndex = 0
    $S.Filling = $false
    Update-SetCounts
    $W.SetPick.add_SelectionChanged({ if (-not $S.Filling) { Update-SetCounts; Set-Words $W.SetText ''; Set-Shown $W.SetFrame $false; Update-Foot } })
    $W.SetCount.add_SelectionChanged({ if (-not $S.Filling) { Update-Foot } })
    $W.GuideLogToggle.add_Click({
        $show = $W.GuideLog.Visibility -ne 'Visible'
        Set-Shown $W.GuideLog $show
        $W.GuideLogToggle.Content = if ($show) { 'Hide details' } else { 'Show details' }
    })
}

function Update-SetCounts {
    # 4, 8, 12 or all of the set that is picked.
    $all = if ($W.SetPick.SelectedItem) { $W.SetPick.SelectedItem.Tag.Count } else { 0 }
    $was = if ($W.SetCount.SelectedItem) { $W.SetCount.SelectedItem.Tag } else { 4 }
    $S.Filling = $true
    $W.SetCount.Items.Clear()
    foreach ($n in (@(4, 8, 12 | Where-Object { $_ -lt $all }) + $all)) {
        $item = New-Object Windows.Controls.ComboBoxItem
        $item.Content = if ($n -eq $all) { "All $n" } else { "$n" }
        $item.Tag = $n
        [void]$W.SetCount.Items.Add($item)
        if ($n -eq $was) { $W.SetCount.SelectedItem = $item }
    }
    if (-not $W.SetCount.SelectedItem) { $W.SetCount.SelectedIndex = 0 }
    $S.Filling = $false
}

function Update-Help {
    for ($n = 0; $n -lt $S.Help.Count; $n++) {
        $open = $n -eq $S.HelpOpen
        Set-Shown $S.Help[$n].Open $open
        $S.Help[$n].Arrow.Text = [string]$(if ($open) { [char]0xE70E } else { [char]0xE70D })
        [Windows.Automation.AutomationProperties]::SetName($S.Help[$n].Head, "$($S.Help[$n].Title.Text), $(if ($open) { 'open' } else { 'closed' })")
    }
}

function Get-Checks {
    # What setup needs from this PC, as it is now: a mark, a sentence, and a button where something can be done about it.
    $gpu = $S.Start.Gpu
    $driver = if ($gpu -and $W.ComfyNew.IsChecked -and -not (Test-NewComfyReady)) { Get-DriverProblem $gpu }
    if (-not $gpu) {
        @{ Kind = 'bad'; Short = 'An NVIDIA graphics card is needed.'; Fix = 'Get the driver'; Do = 'driver'
           Text = 'No NVIDIA graphics card was found. If this PC has one, its driver is missing: get it, restart the PC and open setup again. Cards from AMD and Intel do not work.' }
    } elseif ($driver) { @{ Kind = 'bad'; Short = 'The graphics driver is too old.'; Text = $driver; Fix = 'Get the driver'; Do = 'driver' } }
    elseif ($gpu.VramGB -lt 6) { @{ Kind = 'warn'; Text = "Graphics card: $($gpu.Name -replace '^NVIDIA (GeForce )?', '') with $($gpu.VramGB) GB. ComfyAvatar wants 6 GB or more, so pictures may fail here." } }
    else { @{ Kind = 'good'; Text = "Graphics card: $($gpu.Name -replace '^NVIDIA (GeForce )?', ''), $($gpu.VramGB) GB" } }
    if ($S.Folder) { @{ Kind = $S.Folder.Kind; Short = 'ComfyAvatar cannot be installed in this folder.'; Text = $S.Folder.Text; Fix = 'Open this folder'; Do = 'folder' } }
    if (-not $S.Online) { @{ Kind = 'bad'; Short = 'This PC is not connected to the internet.'; Text = 'This PC is not connected to the internet. Setup needs it for the downloads.'; Fix = 'Network settings'; Do = 'network' } }
}

function Join-Path2([string]$Text) { $Text.Replace(':\', ":$([char]0x2060)\") }   # a path like C:\ComfyAvatar is not broken after its colon

function Update-Place {
    # The two looks at this PC that can change while the window is open.
    if ($S.Start.Preview) { return }
    $S.Folder = Get-FolderProblem $App
    $S.Online = [Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()
}

function Update-GuideState {
    # What is done already, read from the PC.
    if ($S.Start.Preview) { return }
    Update-Place
    $S.Settings = Get-Settings
    $S.Sets = Get-SetsFolder $S.Settings
    $comfy = Get-ConfiguredComfy
    $made = @()
    if ($comfy -and $S.Sets -and (Test-Path -LiteralPath $S.Sets)) {
        foreach ($dir in (Get-SubFolders $S.Sets)) { if (@(Get-Pictures $dir).Count) { $made += Split-Path $dir -Leaf } }
    }
    $S.FirstMade = $made -contains 'first-picture'
    $S.SetMade = @($made | Where-Object { $_ -notlike 'first-picture*' }).Count -gt 0
    $S.Ready = (Test-Installed $comfy) -or ($comfy -and $comfy.Python -and $made.Count -gt 0)
    $S.ReadyPacks = @(if ($S.Ready) { $state = Get-PackState $comfy.Dir; $Catalog.packs | Where-Object { $state[$_.id] -eq 0 } | ForEach-Object { $_.title } })
}

function Get-Pictures([string]$Folder) {
    # The pictures of a set, the newest last. ComfyUI numbers its files: 001-standing_00001_.png.
    if (Test-Path -LiteralPath $Folder) { Get-ChildItem -LiteralPath $Folder -Filter '*_.png' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime }
}

function Get-NextStep { if (-not $S.Ready) { 'install' } elseif (-not $S.FirstMade) { 'first' } else { 'set' } }

function Update-Guide {
    # Draw the steps as they stand. The step to do next is open until the user opens another one.
    $next = Get-NextStep
    if (-not $S.GuidePicked) { $S.GuideOpen = $next }
    $busy = $S.Phase -eq 'install'
    $W.GuideTitle.Text = if ($S.Ready) { 'What would you like to make?' } else { 'Welcome to ComfyAvatar' }
    $W.GuideLead.Text = if ($S.Ready) { 'Open a step to do it. The button at the bottom right always does the open one.' }
        else { 'It makes photos of an invented person on your own PC. Four steps from here to your own pictures: the button at the bottom right always does the next one.' }
    $done = @{ install = $S.Ready; first = $S.FirstMade; set = $S.SetMade; own = $false }
    foreach ($id in $S.GuideSteps.Keys) {
        $row = $S.GuideSteps[$id]
        $open = $S.GuideOpen -eq $id
        $ticked = $done[$id] -and -not ($busy -and $id -eq 'install')
        Set-Shown $row.Open $open
        Set-Shown $row.Tick $ticked
        Set-Shown $row.Num (-not $ticked)
        $dot = if ($ticked) { @('AccentSoft', 'AccentSoft') } elseif ($id -eq $next) { @('Accent', 'Accent') } else { @('Surface', 'StrokeStrong') }
        $row.Dot.SetResourceReference([Windows.Controls.Border]::BackgroundProperty, $dot[0])
        $row.Dot.SetResourceReference([Windows.Controls.Border]::BorderBrushProperty, $dot[1])
        $row.Num.SetResourceReference([Windows.Controls.TextBlock]::ForegroundProperty, $(if ($id -eq $next) { 'OnAccent' } else { 'Text2' }))
        $row.Tick.SetResourceReference([Windows.Controls.TextBlock]::ForegroundProperty, 'Good')
        $row.State.Text = if ($id -eq 'install' -and $busy) { "Installing, $($W.Percent.Text)" } elseif ($S.Making -and $S.Making.Step -eq $id) { 'Working' } elseif ($ticked) { 'Done' } else { '' }
        $row.Arrow.Text = [string]$(if ($open) { [char]0xE70E } else { [char]0xE70D })
        [Windows.Automation.AutomationProperties]::SetName($row.Head, "Step $($row.Number): $($row.Title.Text)$(if ($row.State.Text) { ', ' + $row.State.Text }), $(if ($open) { 'open' } else { 'closed' })")
    }
    if ($S.GuideOpen -eq 'install') { Update-GuideInstall }
    if ($S.GuideOpen -eq 'first' -and -not ($S.Making -and $S.Making.Step -eq 'first')) {
        if ($S.FirstMade) {
            $pic = Get-Pictures (Join-Path $S.Sets 'first-picture') | Select-Object -Last 1
            if ($pic) { Show-Picture $W.FirstImage $W.FirstFrame $pic.FullName }
            Set-Words $W.FirstText 'It works. This is your first picture.'
        } else { Set-Shown $W.FirstFrame $false; Set-Words $W.FirstText $(if ($S.Ready) { '' } else { 'Finish step 1 first.' }) }
    }
    if ($S.GuideOpen -eq 'own') { $W.OwnFlow.Text = "If a window called Templates lies over that page, close it with its X. Then press the W key and click ComfyAvatar-$(Get-FlowName) in the list at the left." }
    foreach ($part in @($W.SetPick, $W.SetCount)) { $part.IsEnabled = -not $S.Making }
    if ($S.Page -eq 'guide') { Update-Foot }
}

function Get-FlowName {
    # The ComfyUI workflow of the picture model that is in use.
    $use = "$($S.Settings.profile)"
    $pack = $Catalog.packs | Where-Object { $_.workflow -and $_.id -eq $(if ($use -eq 'moody-moss') { 'moss' } else { 'stills' }) } | Select-Object -First 1
    if ($pack) { [IO.Path]::GetFileNameWithoutExtension($pack.workflow) } else { 'z-image-turbo' }
}

function Add-Workflow {
    # Setup puts the workflow into ComfyUI's list. For an install from before there was one; a file that is there stays as it is.
    $name = Get-FlowName
    $to = Join-Path $S.Settings.comfy_dir "user\default\workflows\ComfyAvatar-$name.json"
    $from = Join-Path $App "workflows\$name.json"
    if ((Test-Path -LiteralPath $to) -or -not (Test-Path -LiteralPath $from)) { return }
    try { New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null; Copy-Item -LiteralPath $from -Destination $to } catch { Write-Log "workflow: $($_.Exception.Message)" }
}

function Update-GuideInstall {
    $row = $S.GuideSteps.install
    $W.GuideChecks.Children.Clear()
    if ($S.Phase -eq 'install') {
        Set-Words $row.About 'Setup is working. You can leave it alone: the PC does not go to sleep meanwhile.'
        Set-Words $W.GuideGets ''
        return
    }
    if ($S.Ready) {
        Set-Words $row.About 'ComfyUI and the models are on this PC.'
        Set-Words $W.GuideGets $(if ($S.ReadyPacks) { "Installed: $($S.ReadyPacks -join ', ')." })
        return
    }
    Set-Words $row.About 'One click: setup downloads ComfyUI, the program that draws the pictures, and the models it needs, and sets everything up.'
    $goal = if ($S.Dir) { $S.Dir } else { $NewComfyDir }
    $ticked = Get-Ticked
    $have = Get-Copies
    $lines = @(Get-Checks)
    $space = if ($S.Dir) { Get-SpaceProblem (Get-DriveNeeds $ticked $S.Dir ([bool]$W.ComfyNew.IsChecked) $have) }
    if ($space) { $lines += @{ Kind = 'bad'; Text = $space; Fix = 'Free up space'; Do = 'space' } }
    elseif (Test-FirstScan) { $lines += @{ Kind = 'wait'; Text = 'Looking for model files that are on this PC already...' } }
    else {
        $bytes = Get-Bytes
        if ($bytes -gt 0) { $lines += @{ Kind = 'good'; Text = "Download: $(Format-GB $bytes), about $(Format-Wait $bytes) with a 100 Mbit/s connection. There is room for it." } }
        else { $lines += @{ Kind = 'good'; Text = 'Nothing to download: everything is on this PC already.' } }
    }
    $login = @($Catalog.packs | Where-Object { $ticked -contains $_.id } | ForEach-Object { $_.files } | Select-Object -Unique | Where-Object { $Catalog.files.$_.login -and -not $have[$_] -and -not (Test-Model $_ $goal) })
    if ($login) {
        $it = if ($login.Count -eq 1) { 'One file needs' } else { "$($login.Count) files need" }
        $lines += @{ Kind = 'person'; Text = "$it a free account on the website Civitai. Setup shows you what to click, or you skip it: photos work without." }
    }
    foreach ($line in $lines) {
        $one = New-Row 'CheckRow' @('Mark', 'Text', 'Fix')
        Set-Mark $one.Mark $line.Kind
        $one.Text.Text = Join-Path2 $line.Text
        Set-Shown $one.Fix ([bool]$line.Fix)
        if ($line.Fix) { $one.Fix.Content = $line.Fix; $one.Fix.Tag = $line.Do; $one.Fix.add_Click({ Invoke-Help $this.Tag }) }
        [void]$W.GuideChecks.Children.Add($one.Root)
    }
    $names = @($Catalog.packs | Where-Object { $ticked -contains $_.id } | ForEach-Object { $_.title })
    $left = if ($S.LeftOut) { " Left out, because the drive has no room for it: $($S.LeftOut -join ', ')." }
    Set-Words $W.GuideGets "You get: $(if ($names) { $names -join ', ' } else { 'ComfyUI without models' }).$left"
}

function Get-Bytes {
    # All that Install would download now: the models, and for a new ComfyUI PyTorch and the packages, as they are sent.
    $bytes = Get-DownloadBytes (Get-Ticked) $(if ($S.Dir) { $S.Dir } else { $NewComfyDir }) (Get-Copies)
    if ($W.ComfyNew.IsChecked -and -not (Test-NewComfyReady)) { $bytes += 3 * $GB }
    $bytes
}

function Format-Wait([double]$Bytes) {
    # How long a download takes at 100 Mbit/s.
    $min = [math]::Max(1, [math]::Ceiling($Bytes * 8 / 100e6 / 60))
    if ($min -lt 60) { return "$min min" }
    $half = [math]::Round($min / 30) / 2
    "$half hour$(if ($half -ne 1) { 's' })"
}

function Set-FittingPacks {
    # As long as the user has not chosen anything: leave out what the drive has no room for, the first pack last.
    if ($S.Touched -or $S.Start.Packs -or -not $S.Dir) { return }
    $S.LeftOut = @()
    $wanted = @($Catalog.packs | Where-Object { [bool](Test-DefaultPack $_ $S.Start.Gpu $S.Start.RamGB) })
    $have = Get-Copies
    $new = [bool]$W.ComfyNew.IsChecked
    $keep = @($wanted | ForEach-Object { $_.id })
    if (Get-SpaceProblem (Get-DriveNeeds @($keep | Select-Object -First 1) $S.Dir $new $have)) { $wanted = @() }   # not even that fits: say so, with all of it ticked
    foreach ($pack in @($wanted | Select-Object -Skip 1 | Sort-Object { Get-DownloadBytes @($_.id) $S.Dir $have } -Descending)) {
        if (-not (Get-SpaceProblem (Get-DriveNeeds $keep $S.Dir $new $have))) { break }
        $keep = @($keep | Where-Object { $_ -ne $pack.id })
        $S.LeftOut += $pack.title
    }
    foreach ($pack in $Catalog.packs) { $S.Rows[$pack.id].Wanted = $keep -contains $pack.id }
}

function Get-GuideFoot {
    # What the bottom bar offers for the open step: title, text, second and first button, whether the first one works.
    $step = $S.GuideOpen
    if ($S.Making) {
        if ($S.Stopping) { return @('Stopping...', '', '', '', $true) }
        if ($S.AskStop) { return @('Stop making pictures?', 'The finished ones stay. Making the same set again goes on from there.', 'Stop', 'Keep going', $true) }
        return @('', 'You can keep using the PC. It does not go to sleep meanwhile.', 'Stop', '', $true)
    }
    if ($S.Phase -eq 'install') { return @("Installing, $($W.Percent.Text)", $W.TimeLeft.Text, '', 'Show the progress', $true) }
    if ($step -eq 'install' -or -not $step) {
        if ($S.Ready) { return @('', '', 'Add or change models', 'Next step', $true) }
        $why = Find-Obstacle
        $bytes = Get-Bytes
        $size = if (Test-FirstScan) { '' } elseif ($bytes -gt 0) { "$(Format-GB $bytes) to download" } else { 'Nothing to download' }
        return @($size, $(if ($why) { $why } else { 'Everything goes into this folder.' }), 'Choose what to install', 'Install now', (-not $why))
    }
    $wait = if (-not $S.Ready) { 'Install ComfyAvatar first: step 1.' } elseif ($S.Job) { 'One moment...' } else { '' }
    $free = -not $wait
    $look = if ($S.Ready) { 'Open the pictures' } else { '' }
    switch ($step) {
        'first' { if ($S.FirstMade) { @('', '', $look, 'Next: make a photoset', $true) } else { @('', $wait, '', 'Make my first picture', $free) } }
        'set' { $n = if ($W.SetCount.SelectedItem) { $W.SetCount.SelectedItem.Tag } else { 0 }; @('', $wait, $look, "Make $(Format-Count $n 'picture')", ($free -and $n -gt 0)) }
        'own' { @('', $wait, '', 'Open ComfyUI', $free) }
    }
}

function Invoke-GuideFirst {
    if ($S.Making) { $S.AskStop = $false; $S.CloseAfter = $false; Update-Foot; return }
    if ($S.Phase -eq 'install') { Show-Page 'install'; return }
    $step = $S.GuideOpen
    if ($step -eq 'install' -or -not $step) {
        if (-not $S.Ready) { Start-Install; return }
        Open-Step (Get-NextStep)
    } elseif ($step -eq 'first' -and $S.FirstMade) { Open-Step 'set' }
    elseif ($step -eq 'own') {
        Add-Workflow
        Set-Words $W.OwnText (Start-ComfyUI $S.Settings)
    } else { Start-Making $step }
}

function Invoke-GuideSecond {
    if ($S.Making) {
        if (-not $S.AskStop) { $S.AskStop = $true; Update-Foot; [void]$W.First.Focus(); return }
        $S.Stopping = $true
        Update-Foot
        Stop-Job2
        return
    }
    if (-not $S.GuideOpen -or $S.GuideOpen -eq 'install') { Invoke-Help 'choose' } else { Open-Pictures }
}

function Open-Step([string]$Step) {
    $S.GuideOpen = $Step
    $S.GuidePicked = $true
    Update-Guide
    [void]$Window.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::Background, [action]{ if ($S.GuideOpen) { $S.GuideSteps[$S.GuideOpen].Root.BringIntoView() } })
}

# ---- making pictures from the guide ---------------------------------------------------------------

function Start-Making([string]$Step) {
    if ($S.Job -or -not $S.Ready) { return }
    $run = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'menu.ps1'), '-NoOpen', '-Run')
    $S.SetFolder = ''
    if ($Step -eq 'first') { $run += 'test' }
    else {
        $set = $W.SetPick.SelectedItem.Tag
        $run += @('set', '-Set', $set.File, '-Count', "$($W.SetCount.SelectedItem.Tag)")
        $S.SetFolder = Join-Path $S.Sets $set.Name
    }
    $S.Making = @{ Step = $Step; Todo = 0; Made = 0; There = 0; Began = Get-Date; Since = $null; Note = ''; Error = '' }
    $S.Lines.Clear()
    $S.AskStop = $false
    $S.Stopping = $false
    $S.CloseAfter = $false
    Set-Shown $W.GuideNote $false
    Set-Shown $(if ($Step -eq 'first') { $W.FirstFrame } else { $W.SetFrame }) $false
    $bar = Get-MakingBar
    $bar.IsIndeterminate = $true
    Set-Shown $bar $true
    Set-MakingText 'Starting...'
    Start-Beside $PowerShellExe $run { param($line) Read-MakingLine $line } { param($code) Complete-Making $code }
    Set-Awake $true
    Open-Step $Step
}

function Get-MakingBar { if ($S.Making.Step -eq 'first') { $W.FirstBar } else { $W.SetBar } }

function Set-MakingText([string]$Text) { Set-Words $(if ($S.Making.Step -eq 'first') { $W.FirstText } else { $W.SetText }) $Text }

function Read-MakingLine([string]$Line) {
    # What avatar.py prints, in words for somebody who has never seen it. The lines themselves are kept for the details.
    if (-not $Line.Trim()) { return }
    [void]$S.Lines.Add($Line)
    $m = $S.Making
    switch -Regex ($Line) {
        '^set "[^"]*": (\d+) pictures, (\d+) already there, (\d+) to make -> (.+)$' { $m.There = [int]$Matches[2]; $m.Todo = [int]$Matches[3]; $m.Folder = $Matches[4].Trim(); if ($m.Todo) { Set-MakingText 'Starting ComfyUI. This takes about a minute.' } }
        '^chunk \d+:' { $m.Since = Get-Date; Set-MakingText $(if ($m.Made) { Get-MadeText } else { 'Loading the model and making the first picture. This one takes the longest.' }) }
        '^\s*[\d.]+s\s+(\S+\.png)\s*$' {
            $m.Made++
            $m.Last = Get-Date
            if (-not $m.FirstAt) { $m.FirstAt = $m.Last }
            $bar = Get-MakingBar
            $bar.IsIndeterminate = $false
            $bar.Value = $m.Made / [math]::Max(1, $m.Todo)
            $pic = if ($m.Folder) { Join-Path $m.Folder $Matches[1] }
            if ($pic -and $m.Step -eq 'set') { Show-Picture $W.SetImage $W.SetFrame $pic }
            Set-MakingText $(if ($m.Made -ge $m.Todo) { 'Finishing...' } else { Get-MadeText })
        }
        '^note: (.+)$' { $m.Note = $Matches[1] }
        '^\s*(refused|stopped|error):\s*(.+)$' { $m.Error = $Matches[2] }
    }
}

function Get-MadeText {
    $m = $S.Making
    $left = if ($m.Made -gt 1) { '. ' + (Format-Left (($m.Last - $m.FirstAt).TotalSeconds / ($m.Made - 1) * ($m.Todo - $m.Made))) }
    "$($m.Made) of $(Format-Count $m.Todo 'picture') made$left"
}

function Complete-Making([int]$Code) {
    $m = $S.Making
    $stopped = $S.Stopping
    $bar = Get-MakingBar
    Set-Shown $bar $false
    Set-Awake $false
    $took = (Get-Date) - $m.Began
    $time = if ($took.TotalSeconds -lt 90) { "$([int]$took.TotalSeconds) seconds" } else { "$([int][math]::Round($took.TotalMinutes)) minutes" }
    if ($stopped) { Set-MakingText "Stopped. $(Format-Count ($m.There + $m.Made) 'picture') of this set $(if ($m.There + $m.Made -eq 1) { 'is' } else { 'are' }) there." }
    elseif ($Code -eq 0 -and $m.Step -eq 'set') {
        Set-MakingText $(if ($m.Todo) { "$(Format-Count $m.Made 'picture') made in $time." } else { "All $($m.There) pictures are there already. For new ones choose a higher number, or another set." })
        if (-not $m.Todo -and $m.Folder) { $pic = Get-Pictures $m.Folder | Select-Object -Last 1; if ($pic) { Show-Picture $W.SetImage $W.SetFrame $pic.FullName } }
    } elseif ($Code -ne 0) {
        Set-MakingText ''
        $why = if ($m.Error) { $m.Error } else { 'The program that makes the pictures ended early.' }
        Show-Trouble $(if ($m.Made) { "$($m.Made) of $($m.Todo) pictures were made, then it stopped" } else { 'The picture was not made' }) "$(Get-Advice $why)"
    }
    $S.Making = $null
    $S.Stopping = $false
    $S.AskStop = $false
    Update-GuideState
    if ($Code -ne 0 -and -not $stopped) { $W.PageGuide.ScrollToTop() }
    Update-Guide
    if ($Code -eq 0) { [void]$Window.Dispatcher.BeginInvoke([Windows.Threading.DispatcherPriority]::Background, [action]{ $(if ($S.GuideOpen -eq 'first') { $W.FirstFrame } else { $W.SetFrame }).BringIntoView() }) }
    if (-not $Window.IsActive -and -not $stopped) { [Media.SystemSounds]::Asterisk.Play() }
    if ($S.CloseAfter) { $Window.Close() }
}

function Get-Advice([string]$Why) {
    # What to do about a failure, told by the marks such failures leave in the reason, else in the last lines before it.
    # Without a known mark: the reason itself.
    $Why = $Why.Trim()
    $output = (@($S.Lines) | Select-Object -Last 15) -join "`n"
    $known = @(
        @('out of memory|OutOfMemoryError|Allocation on device', 'The graphics card ran out of memory. Close games, video calls and other programs that use it, then try again. If it happens every time, choose Z-Image-Turbo under Models in use.'),
        @('WinError 1455|paging file', 'Windows ran out of memory. Close other programs, keep 20 GB free on C:, then try again.'),
        @('No space left|Errno 28|WinError 112|not enough space|disk is full', 'The drive is full. Free some space, then try again.'),
        @('CUDA driver|driver is too old|No CUDA GPUs|not compiled with CUDA|no kernel image', 'PyTorch cannot use the graphics card. Update the NVIDIA driver, restart the PC and try again.'),
        @('getaddrinfo|could not be resolved|timed out|connection (failed|lost|was|reset|aborted)|actively refused|unreachable|Check the internet connection|\bSSL|CERTIFICATE_', 'The download server could not be reached. Check that web pages open in your browser, turn off a VPN if you use one, then try again.'),
        @('WinError 5\b|WinError 32|Access is denied|PermissionError|being used by another process', 'Another program, often the virus scanner, is holding one of the files. Wait a minute, then try again.'),
        @('not in (the )?list|is not installed|no such file|file not found|value_not_in_list|not in \[', 'A file is missing or has another name. Open Choose and click Install: it gets what is missing and leaves the rest as it is.')
    )
    foreach ($text in @($Why, $output)) { foreach ($pair in $known) { if ($text -match $pair[0]) { return $pair[1] } } }
    $Why.Substring(0, 1).ToUpper() + $Why.Substring(1)
}

function Show-Trouble([string]$Title, [string]$Text) {
    $W.GuideNoteTitle.Text = $Title
    Set-Words $W.GuideNoteText $Text
    $W.GuideLog.Text = (@($S.Lines) | Select-Object -Last 40) -join "`r`n"
    Set-Shown $W.GuideLog $false
    $W.GuideLogToggle.Content = 'Show details'
    $W.GuideNote.SetResourceReference([Windows.Controls.Border]::BackgroundProperty, 'DangerSoft')
    Set-Shown $W.GuideNote $true
    $W.GuideLog.ScrollToEnd()
}

function Show-Picture($Image, $Frame, [string]$Path) {
    if ($Image.Tag -ne $Path) {
        try {
            $bitmap = New-Object Windows.Media.Imaging.BitmapImage
            $bitmap.BeginInit()
            $bitmap.CacheOption = 'OnLoad'   # the file is not held open
            $bitmap.DecodePixelHeight = 680
            $bitmap.UriSource = New-Object Uri $Path
            $bitmap.EndInit()
        } catch { return }   # not a whole picture yet: the next one shows
        $Image.Source = $bitmap
        $Image.Tag = $Path
        $Image.ToolTip = $Path
    }
    Set-Shown $Frame $true
}

function Start-Check {
    # avatar.py check, its answer in the details box.
    if ($S.Job) { return }
    if (-not $S.Ready) { Show-Trouble 'ComfyAvatar is not installed yet' 'Click Install now: it gets everything that is missing.'; $W.PageGuide.ScrollToTop(); return }
    $S.Lines.Clear()
    Start-Beside $PowerShellExe @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'menu.ps1'), '-NoOpen', '-Run', 'check') { param($line) if ($line.Trim()) { [void]$S.Lines.Add($line) } } { param($code)
        Show-Trouble 'What ComfyAvatar found' 'Each part and the files it has or misses. A part you did not install may miss files: that is fine.'
        $W.GuideNote.SetResourceReference([Windows.Controls.Border]::BackgroundProperty, 'AccentSoft')
        Set-Shown $W.GuideLog $true
        $W.GuideLogToggle.Content = 'Hide details'
        $W.GuideLog.ScrollToHome()
        $W.PageGuide.ScrollToTop()
        Update-Foot
    }
    Update-Foot
}

function Set-Awake([bool]$On) {
    # Windows does not put the PC to sleep while setup downloads or pictures are made. The screen may go dark as always.
    if ($S.Native) { [void]$S.Native::SetThreadExecutionState([uint32]$(if ($On) { 2147483649 } else { 2147483648 })) }
}

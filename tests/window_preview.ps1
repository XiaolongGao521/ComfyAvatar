# install.ps1 -Preview <folder>: every page of the setup window, filled with made-up figures, as pictures.
# Nothing is installed, downloaded or searched for. tests/test_window.py runs it too, as a smoke test.

function Wait-Layout { $Window.Dispatcher.Invoke([action]{ }, 'ApplicationIdle') }

function Save-Page([string]$Name) {
    Wait-Layout
    $wide = [int]$W.Canvas.ActualWidth
    $high = [int]$W.Canvas.ActualHeight
    $bmp = New-Object Windows.Media.Imaging.RenderTargetBitmap ([int]($wide * 1.5)), ([int]($high * 1.5)), 144, 144, ([Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($W.Canvas)
    $png = New-Object Windows.Media.Imaging.PngBitmapEncoder
    $png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $path = Join-Path $script:PreviewFolder "$($script:PreviewTheme)-$Name.png"
    $file = [IO.File]::Create($path)
    try { $png.Save($file) } finally { $file.Dispose() }
    Write-Host $path
}

function New-SampleModel([string]$Id, [string]$Folder, [string[]]$Links) {
    $f = $Catalog.files.$Id
    [pscustomobject]@{ Kind = 'pack'; Id = $Id; Name = $f.name; Path = "$Folder\$($f.dir -replace '^models/', '' -replace '/', '\')\$($f.name)"; Folder = $Folder; Bytes = [int64]$f.size
        Packs = @($Catalog.packs | Where-Object { $_.files -contains $Id } | ForEach-Object { $_.title }); Links = @($Links | Where-Object { $_ }) }
}

function Send-Sample([hashtable]$Data) { Read-WorkerLine ('::event ' + ($Data | ConvertTo-Json -Compress -Depth 5)) }

function Write-Preview([string]$Folder) {
    New-Item -ItemType Directory -Force $Folder | Out-Null
    $script:PreviewFolder = (Resolve-Path -LiteralPath $Folder).Path
    $start = $S.Start
    $start.Gpu = [pscustomobject]@{ Name = 'NVIDIA GeForce RTX 4060 Ti'; VramGB = 16; Driver = 610.74 }
    $start.RamGB = 32
    $start.Mode = 'new'; $start.ExistingDir = ''; $start.Packs = $null; $start.Reuse = @()
    foreach ($theme in $(if ($start.Theme) { @($start.Theme) } else { @('light', 'dark') })) {
        $script:PreviewTheme = $theme
        $start.Theme = $theme
        New-SetupWindow $start
        $Window.Width = 1000; $Window.Height = 700
        $Window.WindowStartupLocation = 'Manual'
        $Window.Left = -20000
        $Window.ShowInTaskbar = $false
        $Window.ShowActivated = $false
        $Window.Show()

        $S.Settings = @{ comfy_dir = 'C:\ComfyAvatar\ComfyUI'; port = 8189; profile = 'z-image' }
        $S.Sets = 'C:\ComfyAvatar\ComfyUI\output\sets'
        $S.Scan = @{}   # still looking
        Update-Choose; Show-Scanning; Show-Page 'choose'
        Save-Page '1-choose-looking'
        $S.Scan = $null
        $S.Found = @((New-SampleModel 'z-image-int8' 'D:\ComfyUI\models'), (New-SampleModel 'qwen3-4b' 'D:\ComfyUI\models' 'D:\Old\models\text_encoders\qwen_3_4b_fp8_mixed.safetensors'),
                     (New-SampleModel 'flux-ae' 'D:\ComfyUI\models'), (New-SampleModel 'qwen-image-vae' 'D:\ComfyUI\models'),
                     [pscustomobject]@{ Kind = 'unfinished'; Id = 'wan22-5b'; Name = 'wan2.2_ti2v_5B_fp16.safetensors.part'; Path = 'C:\ComfyAvatar\ComfyUI\models\diffusion_models\wan2.2_ti2v_5B_fp16.safetensors.part'; Folder = 'C:\ComfyAvatar\ComfyUI\models'; Bytes = 3.1 * $GB; Packs = @(); Links = @() },
                     [pscustomobject]@{ Kind = 'other'; Id = $null; Name = 'sd_xl_base_1.0.safetensors'; Path = 'D:\ComfyUI\models\checkpoints\sd_xl_base_1.0.safetensors'; Folder = 'D:\ComfyUI\models'; Bytes = 6.46 * $GB; Packs = @(); Links = @() })
        $S.ScanTime = Get-Date
        Use-Scan
        Save-Page '2-choose'
        $W.PageChoose.ScrollToVerticalOffset(430)
        Save-Page '3-choose-models'
        $W.PageChoose.ScrollToEnd()
        Save-Page '4-choose-options'
        Show-Page 'guide'
        Save-Page '15-guide-welcome'
        $S.Online = $false
        $S.Folder = @{ Kind = 'warn'; Text = 'This folder is in OneDrive, which would upload every model to the cloud. Close this window, move the folder to a place like C:\ComfyAvatar, and start setup there.' }
        Update-Guide
        Save-Page '16-guide-trouble'
        $S.Online = $true
        $S.Folder = $null
        Show-Page 'choose'
        $W.PageChoose.ScrollToTop()
        $W.ComfyHave.IsChecked = $true
        $W.HaveDir.Text = 'D:\Pictures'
        Update-Choose
        Save-Page '5-choose-wrong-folder'
        $W.ComfyNew.IsChecked = $true
        Update-Choose

        Show-Page 'models'
        Save-Page '6-models'

        $sample = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $App 'tests\window_models.json') | ConvertFrom-Json
        $S.Use = $sample
        $S.UseReady = $true
        Show-Use
        Show-Page 'use'
        Save-Page '13-use'
        $S.UseOpen['photos/z-image'] = $true
        $S.UseRows['photos/z-image'].Lists.unet.SelectedIndex = 1
        Update-Use
        Save-Page '14-use-files'
        Show-Use   # as Undo does

        $S.Phase = 'install'
        Initialize-Progress (Get-Ticked) $true
        $S.ComfyReady = $false
        Show-Page 'install'
        Send-Sample @{ event = 'step'; id = 'tools' }
        Send-Sample @{ event = 'step'; id = 'comfy' }
        $S.Steps.comfy.Part = 0.4
        $S.Steps.comfy.Detail.Text = '2.6 GB of about 6.5 GB'
        Send-Sample @{ event = 'note'; text = 'PyTorch for this graphics card (cu130, about 3 GB)' }
        Save-Page '7-install-sign-in'
        Send-Sample @{ event = 'step'; id = 'models' }
        Send-Sample @{ event = 'file'; id = 'moody-moss-int8'; state = 'done' }
        Send-Sample @{ event = 'file'; id = 'waist-slider'; state = 'skipped' }
        Send-Sample @{ event = 'file'; id = 'z-image-int8'; state = 'reused' }
        Send-Sample @{ event = 'file'; id = 'qwen35-9b-int8'; state = 'active' }
        Send-Sample @{ event = 'progress'; id = 'qwen35-9b-int8'; phase = 'download'; done = 4.31 * $GB; size = $Catalog.files.'qwen35-9b-int8'.size; rate = 48.3 * 1MB }
        Save-Page '8-install'
        foreach ($line in @('6 model files to get, 15.4 GB.', '[1/6] Moody-Moss-Mix-V7.2_00001__clean-int8_convrot.safetensors', '  taken from C:\Users\me\Downloads', '[2/6] qwen3.5_9b_int8_convrot.safetensors')) { Write-Output2 $line }
        Set-Shown $W.Log $true
        $W.LogToggle.Content = 'Hide details'
        $S.AskStop = $true
        Update-Foot
        Wait-Layout
        $W.PageInstall.ScrollToEnd()
        Save-Page '9-install-stop'

        $S.LogPath = 'setup-details.log'
        $S.Outcome = 'done'
        function Get-PackState { @{ stills = 0; moss = 0; figure = 1; anime = 0 } }   # only here: what the end looks like
        $S.Dir = 'C:\ComfyAvatar\ComfyUI'
        Show-End
        Save-Page '10-finish'
        Remove-Item function:Get-PackState
        $S.Ready = $true
        $S.ReadyPacks = @('Realistic photos')
        Show-Page 'guide'
        $S.AskStop = $false
        $S.Making = @{ Step = 'first'; Began = Get-Date }
        Read-MakingLine 'set "first-picture": 1 pictures, 0 already there, 1 to make -> C:\sets\first-picture'
        Set-Shown $W.FirstBar $true
        Update-Guide
        Save-Page '17-guide-first'
        $S.Making = @{ Step = 'set'; Began = Get-Date; Todo = 0; Made = 0 }
        $S.FirstMade = $true
        $S.GuideOpen = 'set'
        Set-Shown $W.FirstBar $false
        Set-Shown $W.SetBar $true
        foreach ($line in @('set "day-out": 4 pictures, 0 already there, 4 to make -> C:\sets\day-out', 'chunk 1: 4 pictures', '  31.2s  001-a_00001_.png', '  29.8s  002-b_00001_.png')) { Read-MakingLine $line }
        Update-Guide
        Save-Page '18-guide-set'
        Set-Shown $W.SetBar $false
        $S.Making = $null
        $S.Lines.Add('torch.OutOfMemoryError: Allocation on device')
        Show-Trouble 'The picture was not made' (Get-Advice 'ComfyUI failed')
        $S.GuideOpen = 'own'
        $S.HelpOpen = 1
        Update-Help
        $S.GuidePicked = $true
        Update-Guide
        Save-Page '19-guide-own'
        $W.PageGuide.ScrollToEnd()
        Save-Page '20-guide-questions'
        $S.Ready = $false
        $S.Outcome = 'failed'
        $S.Problem = 'could not download qwen3.5_9b_int8_convrot.safetensors: the connection failed (timed out). Run the installer again to go on from 4.3 GB.'
        Show-End
        Save-Page '11-finish-failed'
        $Window.Width = $Window.MinWidth; $Window.Height = $Window.MinHeight
        $S.Phase = 'choose'
        Show-Page 'choose'
        Save-Page '12-smallest'
        $Window.Close()
    }
    0
}

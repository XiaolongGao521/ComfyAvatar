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
    $p.WaitForExit()
    $p.ExitCode
}

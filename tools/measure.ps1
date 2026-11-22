# Measures a built app folder. Quit the running app first (it is single-instance).
#   .\tools\measure.ps1 -ExeFolder C:\Apps\FloatingCalendarAssistant
param([Parameter(Mandatory)][string]$ExeFolder, [int]$IdleSeconds = 20, [int]$Runs = 3)
$exe = Join-Path $ExeFolder "FloatingCalendarAssistant.exe"
if (-not (Test-Path $exe)) { throw "Not found: $exe" }
$log = Join-Path $env:APPDATA "FloatingCalendarAssistant\app.log"

$files = Get-ChildItem $ExeFolder -Recurse -File
$sizeMB = [math]::Round(($files | Measure-Object Length -Sum).Sum / 1MB, 1)

$startup = @(); $priv = @(); $ws = @()
for ($i = 1; $i -le $Runs; $i++) {
    $before = if (Test-Path $log) { (Get-Item $log).Length } else { 0 }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process $exe -PassThru
    $ready = $false
    while ($sw.Elapsed.TotalSeconds -lt 60) {          # "ready" = the hotkey was registered (written to app.log)
        Start-Sleep -Milliseconds 100
        if (Test-Path $log) {
            $fs = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite'); $fs.Seek($before, 'Begin') | Out-Null
            $text = (New-Object IO.StreamReader($fs)).ReadToEnd(); $fs.Close()
            if ($text -match "Registered global hotkey") { $ready = $true; break }
        }
    }
    $startup += [math]::Round($sw.Elapsed.TotalSeconds, 2)
    Start-Sleep -Seconds $IdleSeconds
    $p.Refresh(); $priv += [math]::Round($p.PrivateMemorySize64 / 1MB, 1); $ws += [math]::Round($p.WorkingSet64 / 1MB, 1)
    Stop-Process $p -Force; Start-Sleep -Seconds 2
    if (-not $ready) { Write-Warning "Run ${i}: hotkey line not seen in app.log (startup time unreliable)" }
}
$out = @"
Folder:              $ExeFolder
Total size:          $sizeMB MB ($($files.Count) files)
Startup to ready:    $($startup -join ', ') s (runs)
Idle private memory: $($priv -join ', ') MB after $IdleSeconds s
Idle working set:    $($ws -join ', ') MB after $IdleSeconds s
"@
$out; $out | Set-Content (Join-Path $env:TEMP "fca_measure.txt")

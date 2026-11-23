# Build the Windows program. Run from the project root in PowerShell:  .\build_exe.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .\.venv\Scripts\python.exe)) { throw "Create the virtual environment first (see docs\INSTALL.md)." }
$py = ".\.venv\Scripts\python.exe"

# A running copy (or a window open inside dist) locks files and makes the build fail.
Get-Process FloatingCalendarAssistant -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
if ((Get-Location).Path -like "*\dist\*") { throw "Run this from the project folder, not from inside dist." }
if ((Get-Location).Path -match "OneDrive") {
    Write-Warning "The project is inside OneDrive. OneDrive can lock files while syncing; if the build fails, move the project to e.g. C:\dev\floating_calendar."
}
foreach ($dir in "dist", "build") {
    for ($i = 1; $i -le 5 -and (Test-Path $dir); $i++) {
        try { Remove-Item -Recurse -Force $dir -ErrorAction Stop }
        catch { Write-Host "Waiting for '$dir' to be released ($i/5)..."; Start-Sleep -Seconds 3 }
    }
    if (Test-Path $dir) { throw "Cannot delete '$dir'. Close any window or program using it (File Explorer, the app), pause OneDrive, or move the project out of OneDrive, then run again." }
}

& $py -m pip install --quiet -r requirements-dev.txt
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed - not building." }
& $py -m PyInstaller packaging\FloatingCalendarAssistant.spec --noconfirm --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
Copy-Item README.TXT dist\FloatingCalendarAssistant\README.TXT -Force   # user guide travels with the program
if (Test-Path credentials.json) { Copy-Item credentials.json dist\FloatingCalendarAssistant\credentials.json -Force; Write-Host "credentials.json copied next to the .exe." }
Write-Host ""
Write-Host "Done: dist\FloatingCalendarAssistant\FloatingCalendarAssistant.exe"
Write-Host "Copy the whole dist\FloatingCalendarAssistant folder wherever you like (e.g. C:\Apps)."

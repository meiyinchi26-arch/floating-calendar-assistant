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
function Remove-Folder($dir) {
    for ($i = 1; $i -le 5 -and (Test-Path $dir); $i++) {
        try { Remove-Item -Recurse -Force $dir -ErrorAction Stop }
        catch { Write-Host "Waiting for '$dir' to be released ($i/5)..."; Start-Sleep -Seconds 3 }
    }
    if (Test-Path $dir) { throw "Cannot delete '$dir'. Close any window or program using it (File Explorer, the app), pause OneDrive, or move the project out of OneDrive, then run again." }
}

& $py -m pip install --quiet -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Could not install the packages." }
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed - not building." }

# Built aside first: the program in dist is replaced only when the new one is complete, and keeps its credentials.json.
$new = "build\dist\FloatingCalendarAssistant"
$old = "dist\FloatingCalendarAssistant"
Remove-Folder build
& $py -m PyInstaller packaging\FloatingCalendarAssistant.spec --noconfirm --distpath build\dist --workpath build\work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
$check = Start-Process "$new\FloatingCalendarAssistant.exe" "--check-build" -Wait -PassThru
if ($check.ExitCode -ne 0) { throw "The program was built, but a part of it does not load. See app.log in %APPDATA%\FloatingCalendarAssistant." }
Copy-Item README.txt $new
$credentials = "credentials.json", "$old\credentials.json" | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($credentials) { Copy-Item $credentials $new; Write-Host "$credentials copied next to the .exe." }
Remove-Folder $old
New-Item -ItemType Directory -Force dist | Out-Null
Move-Item $new $old
Write-Host ""
Write-Host "Done: dist\FloatingCalendarAssistant\FloatingCalendarAssistant.exe"
Write-Host "Copy the whole dist\FloatingCalendarAssistant folder wherever you like (e.g. C:\Apps)."

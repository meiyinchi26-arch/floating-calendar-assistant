# Makes the key that signs the Android releases (once; see docs/RELEASE.md). Run from the project root:  .\tools\make_release_key.ps1
param([string]$Folder = "$HOME\floating-calendar-key")
$ErrorActionPreference = "Stop"

if (Test-Path $Folder) { throw "'$Folder' already exists. Phones only accept updates signed with the first key, so it is not replaced." }
$keytool = @("$env:JAVA_HOME\bin\keytool.exe", "$HOME\android-dev\jdk\bin\keytool.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $keytool) { throw "keytool.exe not found. Install a JDK and set JAVA_HOME." }

$bytes = New-Object byte[] 24
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
$random.GetBytes($bytes)
$env:FCA_NEW_PASSWORD = [BitConverter]::ToString($bytes).Replace("-", "").ToLower()
New-Item -ItemType Directory $Folder | Out-Null
$key = Join-Path $Folder "release.jks"
try {
    & $keytool -genkeypair -keystore $key -storetype PKCS12 -alias release -keyalg RSA -keysize 4096 -validity 20000 `
        -dname "CN=Floating Calendar Assistant" -storepass:env FCA_NEW_PASSWORD
    if ($LASTEXITCODE -ne 0) { throw "keytool failed." }
    [IO.File]::WriteAllText((Join-Path $Folder "ANDROID_KEYSTORE_PASSWORD.txt"), $env:FCA_NEW_PASSWORD)
    [IO.File]::WriteAllText((Join-Path $Folder "ANDROID_KEYSTORE_BASE64.txt"), [Convert]::ToBase64String([IO.File]::ReadAllBytes($key)))
    $sha1 = & $keytool -list -v -keystore $key -alias release -storepass:env FCA_NEW_PASSWORD | Select-String "SHA1: (\S+)"
} finally {
    Remove-Item Env:\FCA_NEW_PASSWORD
}
Write-Host ""
Write-Host "Folder: $Folder   (keep a backup; never share it or put it in the project)"
Write-Host "SHA-1:  $($sha1.Matches[0].Groups[1].Value)   (for the Android client in Google Cloud)"

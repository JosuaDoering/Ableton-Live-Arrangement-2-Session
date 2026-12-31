param([string]$Version = $env:VERSION)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not $Version) { $Version = "1.0.0" }
$env:APP_VERSION = $Version

python -m PyInstaller --clean --noconfirm packaging\AbletonLiveArrangement2SessionWindows.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$exe = "dist\Ableton Live Arrangement 2 Session\Ableton Live Arrangement 2 Session.exe"
if (-not (Test-Path $exe)) { throw "Build failed: $exe is missing." }

$zip = "dist\Ableton-Live-Arrangement-2-Session-$Version-Windows-x64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist\Ableton Live Arrangement 2 Session" -DestinationPath $zip

Write-Host "Done: $zip"

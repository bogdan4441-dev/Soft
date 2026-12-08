# Build the Windows executable + self-test. Run from the repo root in PowerShell.
$ErrorActionPreference = "Stop"
python -m pip install -r requirements-dev.txt
python -m pytest
python -m PyInstaller packaging/windows/B-LumaForge.spec --noconfirm
$result = Join-Path $env:TEMP "blumaforge-selftest.json"
Start-Process -FilePath "dist/B-LumaForge/B-LumaForge.exe" -ArgumentList "--self-test", $result -Wait -NoNewWindow
Get-Content $result
if (-not ((Get-Content $result | ConvertFrom-Json).ok)) { throw "Frozen self-test failed" }
Write-Host "Build OK: dist/B-LumaForge/B-LumaForge.exe"

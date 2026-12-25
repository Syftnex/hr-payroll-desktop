# Build Windows installers (NSIS .exe + MSI) into
# desktop\src-tauri\target\release\bundle\{nsis,msi}\
# Prereqs: Rust stable (MSVC), Node >=20, Python 3.12 with backend installed
# (backend\.venv), Microsoft C++ Build Tools, WebView2 runtime (the NSIS/MSI
# installers bootstrap it if missing). Run from desktop\ or anywhere.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path node_modules)) { npm ci --no-audit --no-fund }
npm run build:windows
Write-Host "`nInstallers:"
Get-ChildItem -Recurse src-tauri\target\release\bundle -Include *.exe, *.msi |
    ForEach-Object { $_.FullName }

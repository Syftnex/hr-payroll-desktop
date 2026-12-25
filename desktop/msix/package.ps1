# Build an MSIX package from the Tauri release binaries.
# Run after: npx tauri build --no-bundle
# Store submission: upload the unsigned .msix; the Store re-signs it.
# Identity/Publisher must match the values Partner Center assigns.
param(
    [string]$Version = "",
    [string]$IdentityName = $env:MSIX_IDENTITY_NAME,
    [string]$Publisher = $env:MSIX_PUBLISHER,
    [string]$PublisherDisplayName = $env:MSIX_PUBLISHER_DISPLAY_NAME,
    [switch]$SignForSideload
)
$ErrorActionPreference = "Stop"
$desktopDir = Resolve-Path (Join-Path $PSScriptRoot "..")
$rootDir = Resolve-Path (Join-Path $desktopDir "..")
if (-not $IdentityName) { $IdentityName = "Syftnex.HRPayroll" }
if (-not $Publisher) { $Publisher = "CN=Syftnex" }
if (-not $PublisherDisplayName) { $PublisherDisplayName = "Syftnex" }
if (-not $Version) {
    $cargo = Get-Content (Join-Path $desktopDir "src-tauri\Cargo.toml") -Raw
    $Version = [regex]::Match($cargo, '(?m)^version\s*=\s*"([^"]+)"').Groups[1].Value
}
if ($Version -notmatch '^\d+\.\d+\.\d+\.\d+$') { $Version = "$Version.0" }

$releaseDir = Join-Path $desktopDir "src-tauri\target\release"
# --no-bundle keeps the Cargo binary name; the bundle renames it to
# the product name. Accept either.
$appExe = @("Syftnex HR Payroll.exe", "syftnex-hr-payroll-desktop.exe") |
    ForEach-Object { Join-Path $releaseDir $_ } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $appExe) { $appExe = Join-Path $releaseDir "syftnex-hr-payroll-desktop.exe" }
$sidecar = Join-Path $releaseDir "hrpayroll-backend.exe"
if (-not (Test-Path $sidecar)) {
    $sidecar = Join-Path $desktopDir "src-tauri\binaries\hrpayroll-backend-x86_64-pc-windows-msvc.exe"
}
foreach ($file in @($appExe, $sidecar)) {
    if (-not (Test-Path $file)) { throw "Missing build output: $file" }
}

$layout = Join-Path $desktopDir "msix\layout"
if (Test-Path $layout) { Remove-Item $layout -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $layout "Assets") | Out-Null
Copy-Item $appExe (Join-Path $layout "Syftnex HR Payroll.exe")
Copy-Item $sidecar (Join-Path $layout "hrpayroll-backend.exe")
Copy-Item (Join-Path $rootDir "LICENSE.md") (Join-Path $layout "LICENSE.md")
$icons = Join-Path $desktopDir "src-tauri\icons"
foreach ($icon in @("StoreLogo.png", "Square44x44Logo.png", "Square71x71Logo.png",
        "Square150x150Logo.png", "Square310x310Logo.png")) {
    Copy-Item (Join-Path $icons $icon) (Join-Path $layout "Assets\$icon")
}
$manifest = Get-Content (Join-Path $PSScriptRoot "AppxManifest.xml") -Raw
$manifest = $manifest.Replace("__IDENTITY_NAME__", $IdentityName)
$manifest = $manifest.Replace("__PUBLISHER__", $Publisher)
$manifest = $manifest.Replace("__PUBLISHER_DISPLAY_NAME__", $PublisherDisplayName)
$manifest = $manifest.Replace("__VERSION__", $Version)
Set-Content (Join-Path $layout "AppxManifest.xml") $manifest -Encoding UTF8

$sdkBin = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Directory |
    Where-Object { $_.Name -match '^10\.' } |
    Sort-Object Name -Descending | Select-Object -First 1
$makeappx = Join-Path $sdkBin.FullName "x64\makeappx.exe"
$outDir = Join-Path $desktopDir "msix\output"
New-Item -ItemType Directory -Force $outDir | Out-Null
$msix = Join-Path $outDir "Syftnex.HR.Payroll_x64.msix"
& $makeappx pack /d $layout /p $msix /o
if ($LASTEXITCODE -ne 0) { throw "makeappx pack failed" }

# Verify the package really carries the app and its backend sidecar.
$verifyDir = Join-Path $desktopDir "msix\verify"
if (Test-Path $verifyDir) { Remove-Item $verifyDir -Recurse -Force }
& $makeappx unpack /p $msix /d $verifyDir | Out-Null
foreach ($file in @("Syftnex HR Payroll.exe", "hrpayroll-backend.exe", "AppxManifest.xml")) {
    if (-not (Test-Path (Join-Path $verifyDir $file))) {
        throw "MSIX verification failed, missing: $file"
    }
}
Write-Host "MSIX verified: app exe + backend sidecar + manifest present"

if ($SignForSideload) {
    # Ephemeral self-signed cert for local sideload testing only.
    $cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher `
        -KeyUsage DigitalSignature -FriendlyName "HR Payroll sideload test" `
        -CertStoreLocation "Cert:\CurrentUser\My" `
        -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
    $password = ConvertTo-SecureString ([guid]::NewGuid().ToString()) -AsPlainText -Force
    $pfx = Join-Path $outDir "sideload-test.pfx"
    Export-PfxCertificate -Cert $cert -FilePath $pfx -Password $password | Out-Null
    $signtool = Join-Path $sdkBin.FullName "x64\signtool.exe"
    & $signtool sign /fd SHA256 /f $pfx /p ([Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($password))) $msix
    if ($LASTEXITCODE -ne 0) { throw "signtool failed" }
    Remove-Item $pfx -Force
    Write-Host "Signed for sideload testing (self-signed, not for Store)"
}
Write-Host "MSIX ready: $msix (version $Version)"

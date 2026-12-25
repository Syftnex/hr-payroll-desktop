# MSIX packaging (Microsoft Store)

Build: `npx tauri build --no-bundle` then `desktop/msix/package.ps1`.
CI does this in the `msix` job and uploads the `.msix` as an artifact
and a release asset.

Store submission: Partner Center assigns the Identity Name, Publisher
and PublisherDisplayName. Set them as repository variables
`MSIX_IDENTITY_NAME`, `MSIX_PUBLISHER`, `MSIX_PUBLISHER_DISPLAY_NAME`
before submitting; the defaults in `package.ps1` are placeholders.
Upload the unsigned `.msix` — the Store re-signs it. For local
sideload testing use `package.ps1 -SignForSideload` (ephemeral
self-signed certificate, deleted after signing).

How the app behaves inside MSIX:

- The Python backend sidecar (`hrpayroll-backend.exe`) ships inside
  the package next to the app executable and is spawned the same way
  as the NSIS install; `package.ps1` verifies both are in the MSIX.
- SQLite data lives under the package's virtualized AppData
  (`%LOCALAPPDATA%\Packages\<identity>\LocalCache\Roaming\com.syftnex.hrpayroll\data`),
  so it survives Store updates and is removed on uninstall. Backup
  export/import in Settings works unchanged; keep backups outside the
  package folder.
- Updates come from the Microsoft Store. The built-in GitHub
  Releases updater detects the `WindowsApps` install path and does
  not run inside MSIX.

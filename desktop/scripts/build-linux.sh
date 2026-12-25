#!/bin/sh
# Build Linux installers (.deb + .AppImage) into
# desktop/src-tauri/target/release/bundle/{deb,appimage}/
# Prereqs: Rust stable, Node >=20, Python backend venv (backend/.venv),
# Tauri Linux deps: libwebkit2gtk-4.1-dev libgtk-3-dev
# libayatana-appindicator3-dev librsvg2-dev libxdo-dev patchelf file
set -e
# appimagetool rejects AppDir files that other users cannot read; a
# restrictive umask (e.g. 0007) makes bundling fail, so normalise it.
umask 022
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"
[ -d node_modules ] || npm ci --no-audit --no-fund
npm run build:linux
echo
echo "Installers:"
find src-tauri/target/release/bundle -maxdepth 2 -type f \( -name '*.deb' -o -name '*.AppImage' \) -print

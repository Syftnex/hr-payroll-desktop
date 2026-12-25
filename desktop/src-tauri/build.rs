fn main() {
    // Declare the app's own commands in the ACL manifest. Without this,
    // Tauri does not capability-gate app commands at all; with it, only
    // windows granted allow-backend-status / allow-retry-backend /
    // allow-open-logs / allow-quit-app (capabilities/default.json, the
    // local splash page) may invoke them — the remote backend origin the
    // window later navigates to cannot.
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "backend_status",
            "retry_backend",
            "open_logs",
            "quit_app",
        ]),
    ))
    .expect("failed to run tauri-build");
}

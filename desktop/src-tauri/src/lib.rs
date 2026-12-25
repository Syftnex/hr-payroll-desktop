//! Syftnex HR & Payroll desktop shell.
//!
//! Lifecycle: single-instance -> spawn bundled Python backend sidecar
//! (PyInstaller onefile, `binaries/hrpayroll-backend`) on a free loopback
//! port with a per-user data dir and a fresh per-attempt nonce
//! (`HRPAYROLL_HEALTH_NONCE`) -> poll `GET /health` and require it to echo
//! that nonce (proving the answering process is the sidecar just spawned,
//! not a local process that won the free-port race) -> navigate the main
//! window to `http://127.0.0.1:<port>/`, where the sidecar serves the React
//! build (the frontend calls same-origin `/api/...`, so it must be served
//! from the backend origin, not `tauri://`). On failure the bundled splash
//! page stays visible with Retry / Open logs / Quit, plus a native dialog.
//! Closing the window or quitting kills the sidecar; a second launch only
//! focuses the existing window, so duplicate backends cannot start.

use std::collections::VecDeque;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Manager, RunEvent, State, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use tauri_plugin_updater::UpdaterExt;

const SIDECAR_NAME: &str = "hrpayroll-backend";
const MAX_START_ATTEMPTS: u32 = 3;
const HEALTH_TIMEOUT: Duration = Duration::from_secs(25);
const HEALTH_INTERVAL: Duration = Duration::from_millis(250);
/// Cap on the /health response we are willing to read: the real response is
/// ~120 bytes; anything larger is not our sidecar (or is misbehaving) and
/// must not be buffered unboundedly.
const MAX_HEALTH_RESPONSE_BYTES: u64 = 16 * 1024;
/// backend-stdout.log rotates to backend-stdout.log.1 at this size (one
/// backup kept), so the log cannot grow without bound.
const MAX_LOG_BYTES: u64 = 5 * 1024 * 1024;
/// Individual sidecar output lines are truncated to this many characters
/// before they reach the log file or the in-memory recent-log buffer.
const MAX_LOG_LINE_CHARS: usize = 8192;

/// Poison-safe lock: if a thread panicked while holding the mutex, recover
/// the guard instead of panicking again — a poisoned lock must never orphan
/// the sidecar by breaking kill/status handling.
fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

#[derive(Clone, Serialize)]
struct BackendStatus {
    /// "starting" | "ready" | "failed"
    state: String,
    message: String,
    port: Option<u16>,
    data_dir: Option<String>,
}

struct BackendState {
    child: Mutex<Option<CommandChild>>,
    status: Mutex<BackendStatus>,
    /// Incremented per spawn; stale child events from older spawns are ignored.
    generation: AtomicU64,
    terminated_generation: AtomicU64,
    shutting_down: AtomicBool,
    update_watcher_started: AtomicBool,
    splash_url: Mutex<Option<tauri::Url>>,
    recent_log: Mutex<VecDeque<String>>,
}

impl Default for BackendState {
    fn default() -> Self {
        Self {
            child: Mutex::new(None),
            status: Mutex::new(BackendStatus {
                state: "starting".into(),
                message: "Starting the local backend…".into(),
                port: None,
                data_dir: None,
            }),
            generation: AtomicU64::new(0),
            terminated_generation: AtomicU64::new(0),
            shutting_down: AtomicBool::new(false),
            update_watcher_started: AtomicBool::new(false),
            splash_url: Mutex::new(None),
            recent_log: Mutex::new(VecDeque::new()),
        }
    }
}

fn set_status(app: &AppHandle, state: &str, message: String, port: Option<u16>) {
    let backend = app.state::<BackendState>();
    let mut status = lock(&backend.status);
    status.state = state.into();
    status.message = message;
    if port.is_some() {
        status.port = port;
    }
}

fn data_dir(app: &AppHandle) -> Result<PathBuf, String> {
    // Per-user app data (never the install folder — FR-INS-003):
    //   Linux   ~/.local/share/com.syftnex.hrpayroll/data
    //   Windows %APPDATA%\com.syftnex.hrpayroll\data
    let dir = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("Could not resolve the application data folder: {e}"))?
        .join("data");
    std::fs::create_dir_all(dir.join("logs"))
        .map_err(|e| format!("Could not create the data folder {}: {e}", dir.display()))?;
    Ok(dir)
}

fn free_loopback_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .map_err(|e| format!("Could not reserve a local port: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("Could not read the reserved local port: {e}"))?
        .port();
    drop(listener);
    // Race window: another local process could bind this port before the
    // sidecar does. That cannot spoof the UI — the health check requires
    Ok(port)
}

/// Fresh 256-bit nonce (64 lowercase hex chars) from the OS RNG, generated
/// per spawn attempt and passed to the sidecar via HRPAYROLL_HEALTH_NONCE.
/// Fail closed: if the OS RNG is unavailable the sidecar is not spawned
/// without a nonce.
fn generate_nonce() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| format!("Could not generate a startup nonce: {e}"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

/// True only if the process on `port` is the sidecar spawned for this
/// attempt: it must answer `GET /health` with 200, our service marker, and
/// the exact per-attempt nonce. The nonce is never sent in the request, so
/// a process that won the free-port race cannot learn and reflect it.
fn health_ok(port: u16, expected_nonce: &str) -> bool {
    let addr = match format!("127.0.0.1:{port}").parse() {
        Ok(addr) => addr,
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
    let request =
        format!("GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    // Bounded read: never buffer an unbounded response from whatever
    // process happens to own this port.
    let mut buf = Vec::new();
    if stream
        .take(MAX_HEALTH_RESPONSE_BYTES)
        .read_to_end(&mut buf)
        .is_err()
    {
        return false;
    }
    let response = String::from_utf8_lossy(&buf);
    if !response.starts_with("HTTP/1.1 200") || !response.contains("syftnex-hr-payroll-desktop") {
        return false;
    }
    match extract_nonce(&response) {
        Some(nonce) => constant_time_eq(nonce.as_bytes(), expected_nonce.as_bytes()),
        None => false,
    }
}

/// Extract the `"nonce": "..."` string value from the health JSON without
/// assuming exact whitespace. Returns None if absent or malformed.
fn extract_nonce(response: &str) -> Option<String> {
    let after_key = response.split_once("\"nonce\"")?.1;
    let after_colon = after_key.trim_start().strip_prefix(':')?;
    let after_quote = after_colon.trim_start().strip_prefix('"')?;
    let end = after_quote.find('"')?;
    Some(after_quote[..end].to_string())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

fn kill_backend(app: &AppHandle) {
    let backend = app.state::<BackendState>();
    let child = lock(&backend.child).take();
    if let Some(child) = child {
        // The PyInstaller onefile bootloader spawns the real backend as its
        // own child; killing only the bootloader orphans the server (still
        // holding the port and database). Kill the whole process tree.
        kill_process_tree(child.pid());
        let _ = child.kill();
    }
}

#[cfg(unix)]
fn kill_process_tree(root_pid: u32) {
    // Collect descendants from /proc (Linux; on macOS /proc is absent and
    // this degrades to killing just the root, which the caller also does).
    let mut tree = vec![root_pid];
    let mut frontier = vec![root_pid];
    while let Some(parent) = frontier.pop() {
        if let Ok(entries) = std::fs::read_dir("/proc") {
            for entry in entries.flatten() {
                let name = entry.file_name();
                let Some(pid) = name.to_str().and_then(|s| s.parse::<u32>().ok()) else {
                    continue;
                };
                if tree.contains(&pid) {
                    continue;
                }
                if let Ok(stat) = std::fs::read_to_string(entry.path().join("stat")) {
                    // stat: pid (comm) state ppid ... — comm may contain
                    // spaces/parens, so parse fields after the last ')'.
                    if let Some(rest) = stat.rsplit(')').next() {
                        let ppid = rest
                            .split_whitespace()
                            .nth(1)
                            .and_then(|s| s.parse::<u32>().ok());
                        if ppid == Some(parent) {
                            tree.push(pid);
                            frontier.push(pid);
                        }
                    }
                }
            }
        }
    }
    for signal in ["-TERM", "-KILL"] {
        for pid in &tree {
            let _ = std::process::Command::new("kill")
                .args([signal, &pid.to_string()])
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null())
                .status();
        }
        std::thread::sleep(Duration::from_millis(300));
    }
}

#[cfg(windows)]
fn kill_process_tree(root_pid: u32) {
    let _ = std::process::Command::new("taskkill")
        .args(["/PID", &root_pid.to_string(), "/T", "/F"])
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status();
}

#[cfg(not(any(unix, windows)))]
fn kill_process_tree(_root_pid: u32) {}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn navigate(app: &AppHandle, url: tauri::Url) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.navigate(url);
    }
    show_main_window(app);
}

fn append_log(app: &AppHandle, data_dir: &PathBuf, line: &str) {
    // Bound every line before it reaches memory or disk.
    let line: String = if line.chars().count() > MAX_LOG_LINE_CHARS {
        let truncated: String = line.chars().take(MAX_LOG_LINE_CHARS).collect();
        format!("{truncated}… [truncated]")
    } else {
        line.to_string()
    };
    let backend = app.state::<BackendState>();
    {
        let mut recent = lock(&backend.recent_log);
        recent.push_back(line.clone());
        while recent.len() > 200 {
            recent.pop_front();
        }
    }
    let log_path = data_dir.join("logs").join("backend-stdout.log");
    rotate_log_if_needed(&log_path);
    if let Ok(mut file) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_path)
    {
        let _ = writeln!(file, "{line}");
    }
}

/// Rotate `backend-stdout.log` to `backend-stdout.log.1` (replacing the
/// previous backup) once it reaches MAX_LOG_BYTES, so shell-captured
/// sidecar output is bounded at ~2x MAX_LOG_BYTES. Best-effort: a failed
/// rotation must never break startup or logging.
fn rotate_log_if_needed(log_path: &PathBuf) {
    let oversized = std::fs::metadata(log_path)
        .map(|metadata| metadata.len() >= MAX_LOG_BYTES)
        .unwrap_or(false);
    if oversized {
        let backup = log_path.with_extension("log.1");
        let _ = std::fs::rename(log_path, backup);
    }
}

fn failure_dialog(app: &AppHandle, detail: &str) {
    let app_for_retry = app.clone();
    app.dialog()
        .message(format!(
            "The local backend could not start.\n\n{detail}\n\n\
             Your data has not been changed. Choose Retry to try again, \
             or Quit and reopen the application. Logs are in the data \
             folder's logs directory (see the start screen)."
        ))
        .title("Syftnex HR & Payroll")
        .kind(MessageDialogKind::Error)
        .buttons(MessageDialogButtons::OkCancelCustom(
            "Retry".into(),
            "Quit".into(),
        ))
        .show(move |retry| {
            if retry {
                start_backend(app_for_retry.clone());
            } else {
                app_for_retry
                    .state::<BackendState>()
                    .shutting_down
                    .store(true, Ordering::SeqCst);
                kill_backend(&app_for_retry);
                app_for_retry.exit(0);
            }
        });
}

/// Spawn the sidecar and wait for health, retrying on a fresh port if the
/// child exits early (e.g. the reserved port was taken in the race window).
fn start_backend(app: AppHandle) {
    std::thread::spawn(move || {
        let backend = app.state::<BackendState>();
        backend.shutting_down.store(false, Ordering::SeqCst);
        kill_backend(&app);

        let dir = match data_dir(&app) {
            Ok(dir) => dir,
            Err(message) => {
                set_status(&app, "failed", message.clone(), None);
                show_main_window(&app);
                failure_dialog(&app, &message);
                return;
            }
        };
        {
            let mut status = lock(&backend.status);
            status.data_dir = Some(dir.display().to_string());
        }

        let mut last_error = String::from("The backend did not respond.");
        for attempt in 1..=MAX_START_ATTEMPTS {
            let generation = backend.generation.fetch_add(1, Ordering::SeqCst) + 1;
            let port = match free_loopback_port() {
                Ok(port) => port,
                Err(message) => {
                    last_error = message;
                    continue;
                }
            };
            set_status(
                &app,
                "starting",
                if attempt == 1 {
                    "Starting the local backend…".into()
                } else {
                    format!("Retrying the local backend (attempt {attempt})…")
                },
                Some(port),
            );

            let nonce = match generate_nonce() {
                Ok(nonce) => nonce,
                Err(message) => {
                    last_error = message;
                    break; // fail closed: never spawn without a nonce
                }
            };
            let db_path = dir.join("hr_payroll.db");
            let database_url = format!(
                "sqlite:///{}",
                db_path.display().to_string().replace('\\', "/")
            );
            let command = match app.shell().sidecar(SIDECAR_NAME) {
                Ok(command) => command,
                Err(e) => {
                    last_error = format!("Bundled backend binary not found: {e}");
                    break; // retrying cannot fix a missing binary
                }
            };
            let spawned = command
                .current_dir(&dir)
                .env("HRPAYROLL_HOST", "127.0.0.1")
                .env("HRPAYROLL_PORT", port.to_string())
                .env("HRPAYROLL_DATA_DIR", dir.display().to_string())
                .env("HRPAYROLL_DATABASE_URL", database_url)
                .env("HRPAYROLL_ENVIRONMENT", "production")
                .env("HRPAYROLL_HEALTH_NONCE", &nonce)
                .spawn();
            let (mut rx, child) = match spawned {
                Ok(pair) => pair,
                Err(e) => {
                    last_error = format!("Could not launch the bundled backend: {e}");
                    continue;
                }
            };
            *lock(&backend.child) = Some(child);

            // Capture sidecar output to the log file; watch for exit.
            let event_app = app.clone();
            let event_dir = dir.clone();
            tauri::async_runtime::spawn(async move {
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(bytes) | CommandEvent::Stderr(bytes) => {
                            let text = String::from_utf8_lossy(&bytes);
                            for line in text.lines() {
                                append_log(&event_app, &event_dir, line);
                            }
                        }
                        CommandEvent::Terminated(payload) => {
                            let state = event_app.state::<BackendState>();
                            state
                                .terminated_generation
                                .store(generation, Ordering::SeqCst);
                            let was_ready = lock(&state.status).state == "ready";
                            let is_current = state.generation.load(Ordering::SeqCst) == generation;
                            if was_ready
                                && is_current
                                && !state.shutting_down.load(Ordering::SeqCst)
                            {
                                // Backend died mid-session: back to the
                                // recovery page instead of a dead webview.
                                let detail = format!(
                                    "The local backend stopped unexpectedly \
                                     (exit code {:?}).",
                                    payload.code
                                );
                                set_status(&event_app, "failed", detail.clone(), None);
                                if let Some(url) = lock(&state.splash_url).clone() {
                                    navigate(&event_app, url);
                                } else {
                                    show_main_window(&event_app);
                                }
                                failure_dialog(&event_app, &detail);
                            }
                        }
                        CommandEvent::Error(message) => {
                            append_log(&event_app, &event_dir, &message);
                        }
                        _ => {}
                    }
                }
            });

            let deadline = Instant::now() + HEALTH_TIMEOUT;
            let mut healthy = false;
            while Instant::now() < deadline {
                if backend.terminated_generation.load(Ordering::SeqCst) == generation {
                    last_error = "The backend exited during startup.".into();
                    break;
                }
                if health_ok(port, &nonce) {
                    healthy = true;
                    break;
                }
                std::thread::sleep(HEALTH_INTERVAL);
            }
            if healthy {
                set_status(&app, "ready", "Backend ready.".into(), Some(port));
                if !backend.update_watcher_started.swap(true, Ordering::SeqCst) {
                    watch_update_requests(app.clone());
                    check_for_update(app.clone(), false);
                }
                match format!("http://127.0.0.1:{port}/").parse::<tauri::Url>() {
                    Ok(url) => navigate(&app, url),
                    Err(e) => {
                        last_error = format!("Invalid local address: {e}");
                        break;
                    }
                }
                return;
            }
            if backend.terminated_generation.load(Ordering::SeqCst) != generation {
                last_error = format!(
                    "The backend did not answer its health check within {} seconds.",
                    HEALTH_TIMEOUT.as_secs()
                );
                kill_backend(&app);
            }
        }

        let recent: Vec<String> = lock(&backend.recent_log)
            .iter()
            .rev()
            .take(5)
            .cloned()
            .collect();
        let detail = if recent.is_empty() {
            last_error
        } else {
            let tail: Vec<String> = recent.into_iter().rev().collect();
            format!("{last_error}\n\nLast backend output:\n{}", tail.join("\n"))
        };
        set_status(&app, "failed", detail.clone(), None);
        show_main_window(&app);
        failure_dialog(&app, &detail);
    });
}

/// One-click update from GitHub Releases (signed; see
/// plugins.updater in tauri.conf.json). `manual` checks report
/// "up to date" and errors; the startup check stays silent unless an
/// update is available.
fn check_for_update(app: AppHandle, manual: bool) {
    // MSIX (Microsoft Store) installs update through the Store; the
    // NSIS/AppImage updater must not run inside the package container.
    if std::env::current_exe()
        .map(|path| path.to_string_lossy().contains("\\WindowsApps\\"))
        .unwrap_or(false)
    {
        if manual {
            update_dialog(
                &app,
                "Updates for the Microsoft Store edition are delivered \
                 through the Microsoft Store.",
            );
        }
        return;
    }
    tauri::async_runtime::spawn(async move {
        let updater = match app.updater() {
            Ok(updater) => updater,
            Err(error) => {
                if manual {
                    update_dialog(&app, &format!("Update check failed: {error}"));
                }
                return;
            }
        };
        match updater.check().await {
            Ok(Some(update)) => {
                let version = update.version.clone();
                let notes = update.body.clone().unwrap_or_default();
                let app_for_install = app.clone();
                app.dialog()
                    .message(format!(
                        "HR Payroll {version} is available.\n\n{notes}\n\n\
                         Download and install it now? The app will restart; \
                         your data stays on this computer."
                    ))
                    .title("Update available")
                    .kind(MessageDialogKind::Info)
                    .buttons(MessageDialogButtons::OkCancelCustom(
                        "Install update".into(),
                        "Later".into(),
                    ))
                    .show(move |install| {
                        if install {
                            install_update(app_for_install.clone(), update);
                        }
                    });
            }
            Ok(None) => {
                if manual {
                    update_dialog(&app, "You are on the latest version.");
                }
            }
            Err(error) => {
                if manual {
                    update_dialog(
                        &app,
                        &format!(
                            "Could not check for updates. Check your internet \
                             connection and try again.\n\n{error}"
                        ),
                    );
                }
            }
        }
    });
}

fn install_update(app: AppHandle, update: tauri_plugin_updater::Update) {
    tauri::async_runtime::spawn(async move {
        // Download first, while the backend still runs; stop it only
        // for the install step so its files are not locked.
        let bytes = match update.download(|_, _| {}, || {}).await {
            Ok(bytes) => bytes,
            Err(error) => {
                update_dialog(&app, &format!("Update download failed: {error}"));
                return;
            }
        };
        app.state::<BackendState>()
            .shutting_down
            .store(true, Ordering::SeqCst);
        kill_backend(&app);
        match update.install(bytes) {
            Ok(()) => app.restart(),
            Err(error) => {
                update_dialog(
                    &app,
                    &format!(
                        "Update install failed: {error}\n\nRestart the app \
                         and try again, or download the installer from \
                         GitHub Releases."
                    ),
                );
                start_backend(app.clone());
            }
        }
    });
}

fn update_dialog(app: &AppHandle, message: &str) {
    app.dialog()
        .message(message.to_string())
        .title("HR Payroll updates")
        .kind(MessageDialogKind::Info)
        .buttons(MessageDialogButtons::Ok)
        .show(|_| {});
}

/// The web UI has no Tauri IPC (it is served by the backend), so its
/// "Check for updates" button drops a flag file in the data folder
/// via the backend; poll for it here.
fn watch_update_requests(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(2));
        if app
            .state::<BackendState>()
            .shutting_down
            .load(Ordering::SeqCst)
        {
            continue;
        }
        if let Ok(dir) = data_dir(&app) {
            let flag = dir.join("update-check.request");
            if flag.exists() {
                let _ = std::fs::remove_file(&flag);
                check_for_update(app.clone(), true);
            }
        }
    });
}

#[tauri::command]
fn backend_status(state: State<'_, BackendState>) -> BackendStatus {
    lock(&state.status).clone()
}

#[tauri::command]
fn retry_backend(app: AppHandle) {
    start_backend(app);
}

#[tauri::command]
fn open_logs(app: AppHandle) {
    if let Ok(dir) = data_dir(&app) {
        let logs = dir.join("logs");
        #[cfg(target_os = "windows")]
        let _ = std::process::Command::new("explorer").arg(&logs).spawn();
        #[cfg(target_os = "macos")]
        let _ = std::process::Command::new("open").arg(&logs).spawn();
        #[cfg(target_os = "linux")]
        let _ = std::process::Command::new("xdg-open").arg(&logs).spawn();
    }
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    app.state::<BackendState>()
        .shutting_down
        .store(true, Ordering::SeqCst);
    kill_backend(&app);
    app.exit(0);
}

pub fn run() {
    let app = tauri::Builder::default()
        // Single instance first: a second launch focuses the running app
        // instead of starting a duplicate backend.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main_window(app);
        }))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(BackendState::default())
        .invoke_handler(tauri::generate_handler![
            backend_status,
            retry_backend,
            open_logs,
            quit_app
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            if let Some(window) = app.get_webview_window("main") {
                if let Ok(url) = window.url() {
                    *lock(&handle.state::<BackendState>().splash_url) = Some(url);
                }
            }
            #[cfg(unix)]
            {
                let signal_app = handle.clone();
                std::thread::spawn(move || {
                    use signal_hook::consts::{SIGINT, SIGTERM};
                    use signal_hook::iterator::Signals;
                    if let Ok(mut signals) = Signals::new([SIGTERM, SIGINT]) {
                        if signals.forever().next().is_some() {
                            signal_app
                                .state::<BackendState>()
                                .shutting_down
                                .store(true, Ordering::SeqCst);
                            kill_backend(&signal_app);
                            signal_app.exit(0);
                        }
                    }
                });
            }
            start_backend(handle);
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { .. } = event {
                let app = window.app_handle().clone();
                app.state::<BackendState>()
                    .shutting_down
                    .store(true, Ordering::SeqCst);
                kill_backend(&app);
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building Syftnex HR & Payroll desktop shell");

    app.run(|app, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            app.state::<BackendState>()
                .shutting_down
                .store(true, Ordering::SeqCst);
            kill_backend(app);
        }
    });
}

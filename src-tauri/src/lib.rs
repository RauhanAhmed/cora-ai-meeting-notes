// Cora desktop shell, Tauri prototype. Mirrors the Electron main process for:
//   1. Python API supervision + cookie handshake + main window (src/main.js)
//   2. menu-bar item (src/main/menu-bar.js)
//   3. floater: transparent, always-on-top, non-activating panel (createFloaterWindow)
//   4. window.electronAPI shim over per-window capabilities (src/preload.js)
//   5. dual-capture start/stop over stdin/SIGINT (src/recording/capture-helper.js)
mod capture;
mod floater;
mod jsc;
mod server;
mod tray;

use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::webview::cookie::{Cookie, SameSite};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, WebviewUrl, WebviewWindowBuilder};

/// Fixed on purpose: capabilities/main.json grants IPC to http://127.0.0.1:8775/*.
pub const PORT: u16 = 8775;
const SHIM_JS: &str = include_str!("shim.js");
const PROBE_JS: &str = include_str!("probe.js");

// SIGTERM/SIGINT (e.g. `kill`, Ctrl-C in a terminal) skip the RunEvent::Exit hook, so the
// handler only sets a flag and a watcher thread asks the app to exit through the normal path.
static TERMINATE: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
extern "C" fn on_terminate(_sig: libc::c_int) {
    TERMINATE.store(true, std::sync::atomic::Ordering::SeqCst);
}

pub struct AppState {
    pub started: Instant,
    pub token: String,
    pub repo: PathBuf,
    pub data_dir: PathBuf,
    pub log_dir: PathBuf,
    pub probe_file: Option<PathBuf>,
    pub phase: Mutex<&'static str>,
    pub capture: Mutex<Option<capture::Handle>>,
    pub server: Mutex<Option<std::process::Child>>,
}

impl AppState {
    fn set_phase(&self, app: &AppHandle, phase: &'static str) {
        *self.phase.lock().unwrap() = phase;
        let _ = app.emit("recording-state", phase);
    }
}

pub fn probe(state: &AppState, payload: Value) {
    if let Some(path) = &state.probe_file {
        use std::io::Write;
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(f, "{}", payload);
        }
    }
}

#[tauri::command]
fn get_recording_state(state: State<'_, AppState>) -> &'static str {
    *state.phase.lock().unwrap()
}

#[tauri::command]
fn get_permission_status() -> Value {
    // Prototype: never probes TCC. Electron's src/main/permissions.js does; not ported.
    json!({ "microphone": "not-checked", "screenRecording": "not-checked", "accessibility": "not-checked" })
}

#[tauri::command]
fn probe_report(state: State<'_, AppState>, payload: Value) {
    probe(&state, payload);
}

/// Test seam: dual-capture --live-test with the fixture WAVs and the replay engine.
/// Never opens a microphone or system-audio tap.
fn capture_args(state: &AppState) -> (PathBuf, Vec<String>) {
    let fixtures = state.repo.join("tests/fixtures/live");
    let bin = state.repo.join("capture/dual-capture");
    let engine = state.repo.join("capture/live-engine");
    let args = vec![
        "--live-test".into(),
        fixtures.join("you.wav").to_string_lossy().into(),
        fixtures.join("them.wav").to_string_lossy().into(),
        "--live-engine".into(),
        engine.to_string_lossy().into(),
        "--live-arg".into(),
        "--replay".into(),
        "--live-arg".into(),
        fixtures.join("hypotheses.jsonl").to_string_lossy().into(),
    ];
    (bin, args)
}

fn start_inner(app: &AppHandle) -> Value {
    let state = app.state::<AppState>();
    {
        let mut cap = state.capture.lock().unwrap();
        if let Some(h) = cap.as_ref() {
            if h.is_running() {
                return json!({ "ok": false, "error": "Already recording." });
            }
        }
        let (bin, args) = capture_args(&state);
        let log = state.log_dir.join("dual-capture-stderr.log");
        let started = Instant::now();
        match capture::spawn(app.clone(), &bin, &args, &log, move |app, code| {
            let st = app.state::<AppState>();
            probe(&st, json!({ "event": "capture-exit", "code": code, "ms": started.elapsed().as_millis() as u64 }));
            st.set_phase(&app, "idle");
        }) {
            Ok(h) => {
                probe(&state, json!({ "event": "capture-spawned", "pid": h.pid }));
                *cap = Some(h);
            }
            Err(e) => return json!({ "ok": false, "error": e.to_string() }),
        }
    }
    state.set_phase(app, "recording");
    json!({ "ok": true })
}

fn stop_inner(app: &AppHandle) -> &'static str {
    let state = app.state::<AppState>();
    let mut cap = state.capture.lock().unwrap();
    if let Some(h) = cap.as_mut() {
        if h.is_running() {
            let latency = h.stop();
            probe(&state, json!({ "event": "stop-latency-ms", "ms": latency.as_millis() as u64 }));
        }
    }
    drop(cap);
    state.set_phase(app, "idle");
    "idle"
}

#[tauri::command]
async fn start_recording(app: AppHandle, _continues_recording_id: Option<String>, _started_from: Option<String>) -> Value {
    tauri::async_runtime::spawn_blocking(move || start_inner(&app)).await.unwrap_or(json!({ "ok": false }))
}

#[tauri::command]
async fn stop_recording(app: AppHandle) -> &'static str {
    tauri::async_runtime::spawn_blocking(move || stop_inner(&app)).await.unwrap_or("idle")
}

pub fn start_from_menu(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let _ = start_inner(&app);
    });
}

pub fn stop_from_menu(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let _ = stop_inner(&app);
    });
}

fn repo_root() -> PathBuf {
    std::env::var("CORA_REPO").map(PathBuf::from).unwrap_or_else(|_| {
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf()
    })
}

pub fn run() {
    let started = Instant::now();
    let repo = repo_root();
    // Lite has its own data folder; the Electron app's folder is never touched.
    let data_dir = std::env::var("VOICECOACH_DATA_DIR").map(PathBuf::from).unwrap_or_else(|_| {
        let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".into());
        PathBuf::from(home).join("Library/Application Support/Cora Lite")
    });
    let log_dir = PathBuf::from(std::env::var("CORA_LOG_DIR").unwrap_or_else(|_| data_dir.join("logs").to_string_lossy().into()));
    std::fs::create_dir_all(&log_dir).ok();
    let probe_file = std::env::var("CORA_PROBE_FILE").ok().map(PathBuf::from);
    let token = server::random_token().expect("token");
    let python = std::env::var("CORA_PYTHON").map(PathBuf::from).unwrap_or_else(|_| server::default_python(&repo));
    let script = repo.join("python/server.py");

    let state = AppState {
        started,
        token: token.clone(),
        repo: repo.clone(),
        data_dir: data_dir.clone(),
        log_dir: log_dir.clone(),
        probe_file: probe_file.clone(),
        phase: Mutex::new("idle"),
        capture: Mutex::new(None),
        server: Mutex::new(None),
    };

    tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            get_recording_state,
            start_recording,
            stop_recording,
            get_permission_status,
            probe_report
        ])
        .setup(move |app| {
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory);
            let handle = app.handle().clone();
            unsafe {
                libc::signal(libc::SIGTERM, on_terminate as usize as libc::sighandler_t);
                libc::signal(libc::SIGINT, on_terminate as usize as libc::sighandler_t);
            }
            let watch = handle.clone();
            std::thread::spawn(move || loop {
                if TERMINATE.load(std::sync::atomic::Ordering::SeqCst) {
                    watch.exit(0);
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
            });
            let st = handle.state::<AppState>();

            // 1. Python API: spawn with the per-process token, wait for health.
            let child = server::spawn(&server::ServerSpec {
                python: &python,
                script: &script,
                data_dir: &data_dir,
                port: PORT,
                token: &token,
                log_path: &log_dir.join("server.log"),
            })?;
            probe(&st, json!({ "event": "server-spawned", "ms": started.elapsed().as_millis() as u64, "pid": child.id() }));
            *st.server.lock().unwrap() = Some(child);
            let health = server::wait_healthy(PORT, Duration::from_secs(20));
            probe(&st, json!({ "event": "server-healthy", "ms": started.elapsed().as_millis() as u64, "waited_ms": health.map(|d| d.as_millis() as u64) }));

            // 2. Recording bar: hidden at start, like createFloaterWindow().
            let floater = WebviewWindowBuilder::new(app, "floater", WebviewUrl::App("floater.html".into()))
                .title("Cora recording")
                .inner_size(360.0, 46.0)
                .decorations(false)
                .transparent(true)
                .shadow(true)
                .resizable(false)
                .always_on_top(true)
                .focusable(false)
                .skip_taskbar(true)
                .visible_on_all_workspaces(true)
                .visible(false)
                .initialization_script(SHIM_JS)
                .initialization_script(if probe_file.is_some() { PROBE_JS } else { "" })
                .build()?;
            let ns = floater.ns_window()?;
            floater::configure_panel(ns);

            // 3. Dashboard: a local placeholder first, then the cookie goes into the
            // WKWebView store (httpOnly, native), then navigate to the Python UI.
            let main = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Cora Lite")
                .inner_size(1280.0, 860.0)
                .min_inner_size(900.0, 600.0)
                .initialization_script(SHIM_JS)
                .initialization_script(if probe_file.is_some() { PROBE_JS } else { "" })
                .build()?;
            // wry turns an unset domain into "" and NSHTTPCookie then returns nil: the cookie
            // is silently dropped. The domain must be explicit.
            let cookie = Cookie::build(("vc_token", token.clone()))
                .domain("127.0.0.1")
                .path("/")
                .http_only(true)
                .same_site(SameSite::Strict)
                .build();
            main.set_cookie(cookie)?;
            main.navigate(format!("http://127.0.0.1:{PORT}/").parse().unwrap())?;

            if std::env::var("CORA_PROBE_CAPTURE").is_ok() {
                let app_probe = handle.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_secs(12));
                    if let Some(w) = app_probe.get_webview_window("main") {
                        let _ = w.eval("window.__coraCaptureTest && window.__coraCaptureTest()");
                    }
                });
            }

            // 4. Menu-bar item.
            tray::install(app)?;
            probe(&st, json!({ "event": "setup-done", "ms": started.elapsed().as_millis() as u64 }));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Cora shell")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                let st = app.state::<AppState>();
                if let Some(h) = st.capture.lock().unwrap().as_mut() {
                    if h.is_running() {
                        h.stop();
                    }
                }
                let child = st.server.lock().unwrap().take();
                if let Some(mut child) = child {
                    server::stop(&mut child);
                }
            }
        });
}

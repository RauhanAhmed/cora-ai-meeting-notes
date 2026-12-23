// Capture supervisor: the Rust twin of src/recording/capture-helper.js for the
// dual-capture binary. Spawn, read stdout lines into typed events, write
// MUTE_MIC/UNMUTE_MIC on stdin, stop with SIGINT and SIGKILL after a timeout.
use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{ChildStdin, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

pub const EXIT_TIMEOUT: Duration = Duration::from_secs(15);

pub struct Handle {
    pub pid: u32,
    stdin: Option<ChildStdin>,
    exited: Arc<(Mutex<Option<Option<i32>>>, Condvar)>,
}

impl Handle {
    pub fn is_running(&self) -> bool {
        self.exited.0.lock().unwrap().is_none()
    }

    pub fn write_line(&mut self, line: &str) {
        if let Some(stdin) = self.stdin.as_mut() {
            let _ = stdin.write_all(format!("{line}\n").as_bytes());
            let _ = stdin.flush();
        }
    }

    /// SIGINT, wait for the helper to exit, SIGKILL after EXIT_TIMEOUT. Returns the stop latency.
    pub fn stop(&mut self) -> Duration {
        let started = Instant::now();
        unsafe { libc::kill(self.pid as i32, libc::SIGINT) };
        let (lock, cv) = &*self.exited;
        let mut guard = lock.lock().unwrap();
        let (g, timeout) = cv.wait_timeout_while(guard, EXIT_TIMEOUT, |e| e.is_none()).unwrap();
        guard = g;
        if timeout.timed_out() {
            eprintln!("[shell] dual-capture did not exit within {:?} of SIGINT; killing it.", EXIT_TIMEOUT);
            unsafe { libc::kill(self.pid as i32, libc::SIGKILL) };
            let _ = cv.wait_timeout_while(guard, Duration::from_secs(2), |e| e.is_none());
        }
        started.elapsed()
    }
}

fn parse_level(line: &str) -> Option<Value> {
    let rest = line.strip_prefix("AUDIO_LEVEL ")?;
    let mut mic = None;
    let mut sys = None;
    for part in rest.split_whitespace() {
        if let Some(v) = part.strip_prefix("mic=") { mic = v.parse::<f64>().ok(); }
        if let Some(v) = part.strip_prefix("sys=") { sys = v.parse::<f64>().ok(); }
    }
    Some(json!({ "mic": mic?, "sys": sys? }))
}

/// One helper stdout line -> (event name, payload), or None for chatter.
pub fn parse_line(line: &str) -> Option<(&'static str, Value)> {
    let line = line.trim();
    if let Some(v) = parse_level(line) {
        return Some(("audio-level", v));
    }
    if let Some(name) = line.strip_prefix("STATUS: MIC_DEVICE ") {
        return Some(("mic-device", json!(name)));
    }
    for (prefix, event, final_) in [("LIVE_FINAL ", "live-caption", true), ("LIVE_PARTIAL ", "live-caption", false)] {
        if let Some(json) = line.strip_prefix(prefix) {
            let mut v: Value = serde_json::from_str(json).ok()?;
            v["final"] = json!(final_);
            return Some((event, v));
        }
    }
    if let Some(json) = line.strip_prefix("LIVE_STATUS ") {
        return serde_json::from_str::<Value>(json).ok().map(|v| ("live-status", v));
    }
    None
}

/// Spawn dual-capture (or any helper speaking the same stdout grammar). `on_exit` runs on the waiter thread.
pub fn spawn(
    app: AppHandle,
    bin: &Path,
    args: &[String],
    log_path: &Path,
    on_exit: impl FnOnce(AppHandle, Option<i32>) + Send + 'static,
) -> std::io::Result<Handle> {
    let mut child = Command::new(bin)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let pid = child.id();
    let stdin = child.stdin.take();
    let stdout = child.stdout.take().expect("stdout piped");
    let stderr = child.stderr.take().expect("stderr piped");

    let app_out = app.clone();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some((event, payload)) = parse_line(&line) {
                let _ = app_out.emit(event, payload);
            }
        }
    });
    let log_path = log_path.to_path_buf();
    std::thread::spawn(move || {
        if let Ok(mut f) = std::fs::File::create(&log_path) {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                let _ = writeln!(f, "{line}");
            }
        }
    });

    let exited: Arc<(Mutex<Option<Option<i32>>>, Condvar)> = Arc::new((Mutex::new(None), Condvar::new()));
    let exited_w = exited.clone();
    std::thread::spawn(move || {
        let code = child.wait().ok().and_then(|s| s.code());
        {
            let (lock, cv) = &*exited_w;
            *lock.lock().unwrap() = Some(code);
            cv.notify_all();
        }
        on_exit(app, code);
    });
    Ok(Handle { pid, stdin, exited })
}


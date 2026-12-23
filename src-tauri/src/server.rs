// Supervises the Python loopback API: spawn with a per-process token, wait for
// /api/health, and stop it on quit. Same contract as src/main.js's pythonProcess.
use std::fs::File;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

pub fn random_token() -> std::io::Result<String> {
    let mut buf = [0u8; 32];
    File::open("/dev/urandom")?.read_exact(&mut buf)?;
    Ok(buf.iter().map(|b| format!("{:02x}", b)).collect())
}

pub struct ServerSpec<'a> {
    pub python: &'a Path,
    pub script: &'a Path,
    pub data_dir: &'a Path,
    pub port: u16,
    pub token: &'a str,
    pub log_path: &'a Path,
}

pub fn spawn(spec: &ServerSpec) -> std::io::Result<Child> {
    let log = File::create(spec.log_path)?;
    let log_err = log.try_clone()?;
    Command::new(spec.python)
        .arg(spec.script)
        .arg("--port")
        .arg(spec.port.to_string())
        .env("VOICECOACH_API_TOKEN", spec.token)
        .env("VOICECOACH_DATA_DIR", spec.data_dir)
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_err))
        .spawn()
}

// GET /api/health over a raw socket: true once the server answers 200.
fn health_ok(port: u16) -> bool {
    let Ok(mut s) = TcpStream::connect(("127.0.0.1", port)) else { return false };
    let _ = s.set_read_timeout(Some(Duration::from_millis(500)));
    let req = format!("GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if s.write_all(req.as_bytes()).is_err() {
        return false;
    }
    // Read the whole (tiny) response: closing early makes the server log a broken pipe as a 500.
    // A read timeout keeps whatever arrived; read_to_end appends before it reports the error.
    let mut buf = Vec::new();
    let _ = s.read_to_end(&mut buf);
    // The Python server answers HTTP/1.0 (BaseHTTPRequestHandler default), so match the version loosely.
    buf.starts_with(b"HTTP/1.") && buf.get(9..12) == Some(b"200")
}

pub fn wait_healthy(port: u16, limit: Duration) -> Option<Duration> {
    let start = Instant::now();
    while start.elapsed() < limit {
        if health_ok(port) {
            return Some(start.elapsed());
        }
        std::thread::sleep(Duration::from_millis(40));
    }
    None
}

pub fn stop(child: &mut Child) {
    unsafe { libc::kill(child.id() as i32, libc::SIGTERM) };
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline {
        if let Ok(Some(_)) = child.try_wait() {
            return;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    let _ = child.kill();
    let _ = child.wait();
}

pub fn default_python(repo: &PathBuf) -> PathBuf {
    let venv = repo.join(".venv/bin/python");
    if venv.exists() { venv } else { PathBuf::from("python3") }
}

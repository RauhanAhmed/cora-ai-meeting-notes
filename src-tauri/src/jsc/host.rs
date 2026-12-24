// Host operations behind the Node-style `require` shim. Synchronous ops answer through
// `__host(op, json)`; asynchronous ones (timers, child processes) answer later through
// `__deliver(json)` on the JS thread, via the channel the engine loop already drains.
use super::Job;
use serde_json::{json, Value};
use std::cell::RefCell;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::Sender;

pub struct Proc {
    child: Child,
    stdin: Option<ChildStdin>,
    done: std::sync::Arc<std::sync::atomic::AtomicBool>,
}

pub struct HostState {
    pub deliver: Sender<Job>,
    pub procs: HashMap<u64, Proc>,
    pub next: u64,
}

thread_local! {
    pub static HOST: RefCell<Option<HostState>> = const { RefCell::new(None) };
}

static DELIVER: std::sync::Mutex<Option<Sender<Job>>> = std::sync::Mutex::new(None);

/// Final values a harness reports through `__host("result", {id, text})`, keyed by run id,
/// so an engine left running by a hung suite cannot overwrite another run's answer.
pub static RESULTS: std::sync::Mutex<Option<std::collections::HashMap<String, String>>> = std::sync::Mutex::new(None);

pub fn install(deliver: Sender<Job>) {
    *DELIVER.lock().unwrap() = Some(deliver.clone());
    HOST.with(|h| *h.borrow_mut() = Some(HostState { deliver, procs: HashMap::new(), next: 1 }));
}

fn b64(data: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for c in data.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            if i <= c.len() {
                out.push(T[((n >> (18 - 6 * i)) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

fn unb64(s: &str) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    let (mut acc, mut bits) = (0u32, 0);
    for c in s.bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            b'=' => break,
            _ => return Err("bad base64".into()),
        } as u32;
        acc = acc << 6 | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
        }
    }
    Ok(out)
}

/// This engine's delivery channel. Called on the JS thread; the sender is then moved into
/// the threads the op starts, so messages always reach the engine that started them.
pub fn sender() -> Option<Sender<Job>> {
    HOST.with(|h| h.borrow().as_ref().map(|st| st.deliver.clone()))
}

/// Deliver a message to the engine that owns `tx`.
pub fn send(tx: &Sender<Job>, job: Value) {
    let _ = tx.send(Job::Deliver(job.to_string()));
}

fn ok(v: Value) -> Value {
    json!({ "ok": v })
}
fn err<E: std::fmt::Display>(e: E) -> Value {
    json!({ "err": e.to_string() })
}

/// Dispatch one synchronous host op. Returns {"ok": ...} or {"err": "..."}.
pub fn sync_op(op: &str, a: &Value) -> Value {
    let s = |k: &str| a.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
    match op {
        "fs.read" => match std::fs::read(s("p")) {
            Ok(d) => ok(json!(b64(&d))),
            Err(e) => err(e),
        },
        "fs.write" => {
            let data = match unb64(&s("b64")) {
                Ok(d) => d,
                Err(e) => return err(e),
            };
            let res = if a.get("append").and_then(|v| v.as_bool()).unwrap_or(false) {
                std::fs::OpenOptions::new().create(true).append(true).open(s("p")).and_then(|mut f| f.write_all(&data))
            } else {
                std::fs::write(s("p"), &data)
            };
            res.map(|_| ok(Value::Null)).unwrap_or_else(err)
        }
        "fs.exists" => ok(json!(std::path::Path::new(&s("p")).exists())),
        "fs.stat" => match std::fs::metadata(s("p")) {
            Ok(m) => {
                let mtime = m.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map(|d| d.as_millis() as f64).unwrap_or(0.0);
                use std::os::unix::fs::PermissionsExt;
                ok(json!({ "size": m.len(), "mtimeMs": mtime, "mode": m.permissions().mode(), "isFile": m.is_file(), "isDirectory": m.is_dir() }))
            }
            Err(e) => err(e),
        },
        "fs.mkdir" => std::fs::create_dir_all(s("p")).map(|_| ok(Value::Null)).unwrap_or_else(err),
        "fs.readdir" => match std::fs::read_dir(s("p")) {
            Ok(rd) => ok(json!(rd.filter_map(|e| e.ok()).map(|e| e.file_name().to_string_lossy().into_owned()).collect::<Vec<_>>())),
            Err(e) => err(e),
        },
        "fs.rm" => {
            let p = std::path::PathBuf::from(s("p"));
            let rec = a.get("recursive").and_then(|v| v.as_bool()).unwrap_or(false);
            let res = if p.is_dir() {
                if rec { std::fs::remove_dir_all(&p) } else { std::fs::remove_dir(&p) }
            } else {
                std::fs::remove_file(&p)
            };
            match res {
                Ok(_) => ok(Value::Null),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => ok(Value::Null),
                Err(e) => err(e),
            }
        }
        "fs.chmod" => {
            use std::os::unix::fs::PermissionsExt;
            let mode = a.get("mode").and_then(|v| v.as_u64()).unwrap_or(0o644) as u32;
            std::fs::set_permissions(s("p"), std::fs::Permissions::from_mode(mode)).map(|_| ok(Value::Null)).unwrap_or_else(err)
        }
        "fs.utimes" => {
            let secs = |k: &str| a.get(k).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let times = [(secs("atime"), 0), (secs("mtime"), 0)];
            let ts: Vec<libc::timespec> = times.iter().map(|(v, _)| libc::timespec { tv_sec: v.floor() as libc::time_t, tv_nsec: ((v - v.floor()) * 1e9) as _ }).collect();
            let c = std::ffi::CString::new(s("p")).unwrap_or_default();
            let r = unsafe { libc::utimensat(libc::AT_FDCWD, c.as_ptr(), ts.as_ptr(), 0) };
            if r == 0 { ok(Value::Null) } else { err(std::io::Error::last_os_error()) }
        }
        "fs.cp" => {
            // Recursive copy keeps symlinks and modes, as a .app bundle needs.
            let st = std::process::Command::new("/bin/cp").arg("-Rp").arg(s("from")).arg(s("to")).status();
            match st {
                Ok(s) if s.success() => ok(Value::Null),
                Ok(s) => err(format!("cp failed: {s}")),
                Err(e) => err(e),
            }
        }
        "fs.rename" => std::fs::rename(s("from"), s("to")).map(|_| ok(Value::Null)).unwrap_or_else(err),
        "fs.mkdtemp" => {
            // Like Node: prefix + 6 random characters, unique per call.
            let mut rnd = [0u8; 6];
            let _ = std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut rnd));
            let suffix: String = rnd.iter().map(|b| (b'a' + b % 26) as char).collect();
            let p = format!("{}{}", s("prefix"), suffix);
            std::fs::create_dir_all(&p).map(|_| ok(json!(p))).unwrap_or_else(err)
        }
        "crypto.hash" => {
            use sha2::Digest;
            let data = unb64(&s("b64")).unwrap_or_default();
            let hex = |bytes: &[u8]| bytes.iter().map(|b| format!("{:02x}", b)).collect::<String>();
            match s("alg").as_str() {
                "sha256" => ok(json!(hex(&sha2::Sha256::digest(&data)))),
                "sha512" => ok(json!(hex(&sha2::Sha512::digest(&data)))),
                other => err(format!("unsupported hash {other}")),
            }
        }
        "os.info" => ok(json!({
            "execPath": exec_path(),
            "homedir": std::env::var("HOME").unwrap_or_default(),
            "tmpdir": std::env::temp_dir().to_string_lossy().trim_end_matches('/').to_string(),
            "arch": std::env::consts::ARCH,
            "cpus": std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1),
        })),
        "crypto.random" => {
            let n = a.get("n").and_then(|v| v.as_u64()).unwrap_or(16) as usize;
            let mut buf = vec![0u8; n];
            std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut buf)).map(|_| ok(json!(b64(&buf)))).unwrap_or_else(err)
        }
        "child.write" | "child.end" | "child.kill" => child_op(op, a),
        "child.spawn" => spawn_child(a),
        "http.listen" => http_listen(a),
        "http.respond" => http_respond(a),
        "http.request" => {
            http_request(a);
            ok(Value::Null)
        }
        "log" => {
            eprintln!("[js {}] {}", s("level"), s("text"));
            ok(Value::Null)
        }
        "result" => {
            RESULTS.lock().unwrap().get_or_insert_with(Default::default).insert(s("id"), s("text"));
            ok(Value::Null)
        }
        "timer.start" => {
            timer(a.get("id").and_then(|v| v.as_u64()).unwrap_or(0), a.get("ms").and_then(|v| v.as_u64()).unwrap_or(0));
            ok(Value::Null)
        }
        _ => err(format!("unknown host op {op}")),
    }
}

fn child_op(op: &str, a: &Value) -> Value {
    let id = a.get("id").and_then(|v| v.as_u64()).unwrap_or(0);
    HOST.with(|h| {
        let mut b = h.borrow_mut();
        let st = match b.as_mut() {
            Some(st) => st,
            None => return err("no host"),
        };
        let Some(p) = st.procs.get_mut(&id) else { return err("no such process") };
        match op {
            "child.write" => {
                let data = match unb64(a.get("b64").and_then(|v| v.as_str()).unwrap_or("")) {
                    Ok(d) => d,
                    Err(e) => return err(e),
                };
                match p.stdin.as_mut() {
                    Some(w) => w.write_all(&data).map(|_| ok(Value::Null)).unwrap_or_else(err),
                    None => err("stdin closed"),
                }
            }
            "child.end" => {
                p.stdin = None;
                ok(Value::Null)
            }
            _ => {
                let sig = a.get("signal").and_then(|v| v.as_str()).unwrap_or("SIGTERM");
                let num = match sig {
                    "SIGKILL" => libc::SIGKILL,
                    "SIGINT" => libc::SIGINT,
                    "SIGHUP" => libc::SIGHUP,
                    _ => libc::SIGTERM,
                };
                unsafe { libc::kill(p.child.id() as i32, num) };
                ok(Value::Null)
            }
        }
    })
}

/// Spawn a child process. stdout/stderr/exit arrive later as deliveries {ev, id, ...}.
pub fn spawn_child(a: &Value) -> Value {
    let cmd = a.get("cmd").and_then(|v| v.as_str()).unwrap_or("");
    let args: Vec<String> = a.get("args").and_then(|v| v.as_array()).map(|v| v.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
    let mut c = Command::new(cmd);
    c.args(&args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    if let Some(cwd) = a.get("cwd").and_then(|v| v.as_str()) {
        c.current_dir(cwd);
    }
    if let Some(env) = a.get("env").and_then(|v| v.as_object()) {
        c.env_clear();
        for (k, v) in env {
            if let Some(v) = v.as_str() {
                c.env(k, v);
            }
        }
    }
    let mut child = match c.spawn() {
        Ok(c) => c,
        Err(e) => return err(e),
    };
    let stdin = child.stdin.take();
    let mut out = child.stdout.take();
    let mut errs = child.stderr.take();
    let id = HOST.with(|h| {
        let mut b = h.borrow_mut();
        let st = b.as_mut().expect("host installed");
        let id = st.next;
        st.next += 1;
        id
    });
    let tx = sender().expect("host installed");
    let pump = |mut r: Box<dyn Read + Send>, ev: &'static str| {
        let tx = tx.clone();
        std::thread::spawn(move || {
            let mut buf = [0u8; 16 * 1024];
            loop {
                match r.read(&mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => send(&tx, json!({ "ev": ev, "id": id, "b64": b64(&buf[..n]) })),
                }
            }
        });
    };
    if let Some(o) = out.take() {
        pump(Box::new(o), "stdout");
    }
    if let Some(e) = errs.take() {
        pump(Box::new(e), "stderr");
    }
    let pid = child.id();
    HOST.with(|h| {
        if let Some(st) = h.borrow_mut().as_mut() {
            st.procs.insert(id, Proc { child, stdin, done: std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false)) });
        }
    });
    // Poll for exit on the JS thread (the Child lives in the table there) until it is reaped.
    let done = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let watch = done.clone();
    let tx = sender().expect("host installed");
    HOST.with(|h| {
        if let Some(st) = h.borrow_mut().as_mut() {
            if let Some(p) = st.procs.get_mut(&id) {
                p.done = done;
            }
        }
    });
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_millis(50));
        if watch.load(std::sync::atomic::Ordering::SeqCst) {
            break;
        }
        send(&tx, json!({ "ev": "poll", "id": id }));
    });
    ok(json!({ "id": id, "pid": pid }))
}

/// Called on the JS thread when a "reap" delivery arrives: report exit if the child has ended.
pub fn reap(id: u64) -> Option<Value> {
    HOST.with(|h| {
        let mut b = h.borrow_mut();
        let st = b.as_mut()?;
        let p = st.procs.get_mut(&id)?;
        match p.child.try_wait() {
            Ok(Some(status)) => {
                use std::os::unix::process::ExitStatusExt;
                let code = status.code();
                let signal = status.signal().map(|s| match s {
                    libc::SIGKILL => "SIGKILL",
                    libc::SIGINT => "SIGINT",
                    libc::SIGHUP => "SIGHUP",
                    _ => "SIGTERM",
                });
                p.done.store(true, std::sync::atomic::Ordering::SeqCst);
                st.procs.remove(&id);
                Some(json!({ "ev": "exit", "id": id, "code": code, "signal": signal }))
            }
            _ => None,
        }
    })
}

/// Timer: fires one delivery after `ms`.
pub fn timer(id: u64, ms: u64) {
    let Some(tx) = sender() else { return };
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(ms));
        send(&tx, json!({ "ev": "timer", "id": id }));
    });
}

// ---- HTTP -------------------------------------------------------------------------------
// Server: one accept thread, one thread per connection. Each request is delivered to JS as
// {ev:"req", srv, id, method, url, headers, b64}; JS answers with http.respond, which writes the
// response on the stored socket. Client: raw HTTP/1.1 over TCP for http://, curl for https://.
static SOCKETS: std::sync::Mutex<Option<HashMap<u64, std::net::TcpStream>>> = std::sync::Mutex::new(None);
static NEXT_HTTP: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);

fn next_http_id() -> u64 {
    NEXT_HTTP.fetch_add(1, std::sync::atomic::Ordering::SeqCst)
}

fn http_listen(a: &Value) -> Value {
    let port = a.get("port").and_then(|v| v.as_u64()).unwrap_or(0) as u16;
    let host = a.get("host").and_then(|v| v.as_str()).unwrap_or("127.0.0.1").to_string();
    let listener = match std::net::TcpListener::bind((host.as_str(), port)) {
        Ok(l) => l,
        Err(e) => return err(e),
    };
    let local = listener.local_addr().map(|a| a.port()).unwrap_or(0);
    let srv = next_http_id();
    let tx = sender().expect("host installed");
    std::thread::spawn(move || {
        for conn in listener.incoming().flatten() {
            let tx = tx.clone();
            std::thread::spawn(move || serve_connection(srv, conn, &tx));
        }
    });
    ok(json!({ "id": srv, "port": local }))
}

fn serve_connection(srv: u64, mut conn: std::net::TcpStream, tx: &Sender<Job>) {
    use std::io::BufRead;
    let mut reader = std::io::BufReader::new(conn.try_clone().unwrap());
    let mut line = String::new();
    if reader.read_line(&mut line).unwrap_or(0) == 0 {
        return;
    }
    let mut parts = line.split_whitespace();
    let method = parts.next().unwrap_or("GET").to_string();
    let url = parts.next().unwrap_or("/").to_string();
    let mut headers = serde_json::Map::new();
    let mut len = 0usize;
    loop {
        let mut h = String::new();
        if reader.read_line(&mut h).unwrap_or(0) == 0 {
            break;
        }
        let h = h.trim_end();
        if h.is_empty() {
            break;
        }
        if let Some((k, v)) = h.split_once(':') {
            let k = k.trim().to_ascii_lowercase();
            let v = v.trim().to_string();
            if k == "content-length" {
                len = v.parse().unwrap_or(0);
            }
            headers.insert(k, Value::String(v));
        }
    }
    let mut body = vec![0u8; len];
    let _ = reader.read_exact(&mut body);
    let id = next_http_id();
    SOCKETS.lock().unwrap().get_or_insert_with(HashMap::new).insert(id, conn);
    send(tx, json!({ "ev": "req", "srv": srv, "id": id, "method": method, "url": url, "headers": headers, "b64": b64(&body) }));
}

fn http_respond(a: &Value) -> Value {
    let id = a.get("id").and_then(|v| v.as_u64()).unwrap_or(0);
    let status = a.get("status").and_then(|v| v.as_u64()).unwrap_or(200);
    let body = unb64(a.get("b64").and_then(|v| v.as_str()).unwrap_or("")).unwrap_or_default();
    let mut head = format!("HTTP/1.1 {status} OK\r\nConnection: close\r\nContent-Length: {}\r\n", body.len());
    if let Some(hs) = a.get("headers").and_then(|v| v.as_object()) {
        for (k, v) in hs {
            if let Some(v) = v.as_str() {
                head.push_str(&format!("{k}: {v}\r\n"));
            }
        }
    }
    head.push_str("\r\n");
    let mut guard = SOCKETS.lock().unwrap();
    let Some(conn) = guard.get_or_insert_with(HashMap::new).remove(&id) else { return err("no such request") };
    let mut conn = conn;
    let r = conn.write_all(head.as_bytes()).and_then(|_| conn.write_all(&body));
    let _ = conn.shutdown(std::net::Shutdown::Both);
    r.map(|_| ok(Value::Null)).unwrap_or_else(err)
}

fn http_request(a: &Value) {
    let id = a.get("id").and_then(|v| v.as_u64()).unwrap_or(0);
    let url = a.get("url").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let method = a.get("method").and_then(|v| v.as_str()).unwrap_or("GET").to_string();
    let body = unb64(a.get("b64").and_then(|v| v.as_str()).unwrap_or("")).unwrap_or_default();
    let headers: Vec<(String, String)> = a.get("headers").and_then(|v| v.as_object()).map(|o| o.iter().filter_map(|(k, v)| v.as_str().map(|v| (k.clone(), v.to_string()))).collect()).unwrap_or_default();
    let Some(tx) = sender() else { return };
    std::thread::spawn(move || {
        let res = if url.starts_with("http://") {
            plain_request(&url, &method, &headers, &body)
        } else {
            curl_request(&url, &method, &headers, &body)
        };
        match res {
            Ok((status, resp_headers, data)) => send(&tx, json!({ "ev": "res", "id": id, "status": status, "headers": resp_headers, "b64": b64(&data) })),
            Err(e) => send(&tx, json!({ "ev": "reqerr", "id": id, "message": e })),
        }
    });
}

fn plain_request(url: &str, method: &str, headers: &[(String, String)], body: &[u8]) -> Result<(u16, Value, Vec<u8>), String> {
    use std::io::BufRead;
    let rest = url.trim_start_matches("http://");
    let (hostport, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    let mut s = std::net::TcpStream::connect(hostport).map_err(|e| e.to_string())?;
    let mut req = format!("{method} {path} HTTP/1.1\r\nHost: {hostport}\r\nConnection: close\r\nContent-Length: {}\r\n", body.len());
    for (k, v) in headers {
        req.push_str(&format!("{k}: {v}\r\n"));
    }
    req.push_str("\r\n");
    s.write_all(req.as_bytes()).and_then(|_| s.write_all(body)).map_err(|e| e.to_string())?;
    let mut reader = std::io::BufReader::new(s);
    let mut status_line = String::new();
    reader.read_line(&mut status_line).map_err(|e| e.to_string())?;
    let status: u16 = status_line.split_whitespace().nth(1).and_then(|s| s.parse().ok()).ok_or("bad status line")?;
    let mut hs = serde_json::Map::new();
    loop {
        let mut h = String::new();
        reader.read_line(&mut h).map_err(|e| e.to_string())?;
        let h = h.trim_end();
        if h.is_empty() {
            break;
        }
        if let Some((k, v)) = h.split_once(':') {
            hs.insert(k.trim().to_ascii_lowercase(), Value::String(v.trim().to_string()));
        }
    }
    let mut data = Vec::new();
    reader.read_to_end(&mut data).map_err(|e| e.to_string())?;
    Ok((status, Value::Object(hs), data))
}

fn curl_request(url: &str, method: &str, headers: &[(String, String)], body: &[u8]) -> Result<(u16, Value, Vec<u8>), String> {
    let mut c = Command::new("/usr/bin/curl");
    c.args(["-sS", "-L", "-X", method, "-w", "\n%{http_code}", url]);
    for (k, v) in headers {
        c.arg("-H").arg(format!("{k}: {v}"));
    }
    if !body.is_empty() {
        c.arg("--data-binary").arg("@-");
        c.stdin(Stdio::piped());
    }
    c.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = c.spawn().map_err(|e| e.to_string())?;
    if !body.is_empty() {
        child.stdin.take().map(|mut i| i.write_all(body));
    }
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    let mut data = out.stdout;
    let cut = data.iter().rposition(|b| *b == b'\n').ok_or("no status")?;
    let status: u16 = String::from_utf8_lossy(&data[cut + 1..]).trim().parse().map_err(|_| "bad status")?;
    data.truncate(cut);
    Ok((status, json!({}), data))
}

/// Interpreter used for `process.execPath` (shebang stubs in the suites). CORA_NODE wins;
/// otherwise the first `node` on PATH. Not used by the app itself.
fn exec_path() -> String {
    if let Ok(p) = std::env::var("CORA_NODE") {
        return p;
    }
    std::env::var("PATH")
        .unwrap_or_default()
        .split(':')
        .map(|d| format!("{d}/node"))
        .find(|p| std::path::Path::new(p).is_file())
        .unwrap_or_else(|| "/usr/bin/false".into())
}

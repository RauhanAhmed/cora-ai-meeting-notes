// Debug and `--test` builds only (scripts/build-tauri.sh): lets the whole-app test look into the pages and main.js, as DevTools does for
// Electron. Off unless CORA_TEST_PORT is set; a release build does not contain it.
use std::io::{BufRead, BufReader, Read, Write};
use tauri::Manager;

pub fn open() {
    let Some(port) = std::env::var("CORA_TEST_PORT").ok().and_then(|p| p.parse::<u16>().ok()) else { return };
    let Ok(listener) = std::net::TcpListener::bind(("127.0.0.1", port)) else { return };
    std::thread::spawn(move || {
        for mut c in listener.incoming().flatten() {
            let mut r = BufReader::new(c.try_clone().unwrap());
            let (mut where_, mut len) = (String::new(), 0usize);
            let _ = r.read_line(&mut where_);
            loop {
                let mut h = String::new();
                if r.read_line(&mut h).unwrap_or(0) == 0 || h.trim().is_empty() { break; }
                if let Some(v) = h.to_ascii_lowercase().strip_prefix("content-length:") { len = v.trim().parse().unwrap_or(0); }
            }
            let mut code = vec![0u8; len];
            let _ = r.read_exact(&mut code);
            let out = answer(where_.split_whitespace().nth(1).unwrap_or("/"), String::from_utf8_lossy(&code).into_owned());
            let _ = write!(c, "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{}", out.len(), out);
        }
    });
}

/// /pages lists them; /main runs code in main.js's engine; /<text> in the page whose address has that text.
fn answer(path: &str, code: String) -> String {
    let app = crate::ui::APP.get().unwrap();
    let pages: Vec<_> = app.webview_windows().into_values().filter_map(|w| Some((w.url().ok()?.to_string(), w))).collect();
    match path {
        "/pages" => serde_json::to_string(&pages.iter().map(|(u, w)| (u, w.is_visible().unwrap_or(false))).collect::<Vec<_>>()).unwrap(),
        "/main" => crate::ui::ENGINE.get().unwrap().eval(&code).unwrap_or_else(|e| format!("THREW {e}")),
        _ => {
            let Some((_, w)) = pages.iter().find(|(u, _)| u.contains(&path[1..])) else { return String::new() };
            let (tx, rx) = std::sync::mpsc::channel();
            let _ = w.eval_with_callback(code, move |v| { let _ = tx.send(v); });
            rx.recv_timeout(std::time::Duration::from_secs(5)).unwrap_or_default()
        }
    }
}

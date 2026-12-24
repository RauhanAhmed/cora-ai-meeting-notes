// The Rust half of js/electron.js: each `ui.*` call from the shared main.js lands in op(), and
// what happens on the Mac goes back with tell(). Runs on the JS thread; the main thread never
// waits for it, so a busy main.js cannot freeze a window.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use tauri::menu::{CheckMenuItem, IsMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::webview::cookie::{Cookie, SameSite};
use tauri::webview::{NewWindowResponse, PageLoadEvent, PermissionResponse};
use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, Wry};

use crate::{jsc::Engine, mac};

pub static APP: OnceLock<AppHandle> = OnceLock::new();
pub static ENGINE: OnceLock<Engine> = OnceLock::new();
pub static BOOT: OnceLock<Value> = OnceLock::new();
pub static UI_DIR: OnceLock<PathBuf> = OnceLock::new();
pub static DASHBOARD: OnceLock<String> = OnceLock::new(); // "http://127.0.0.1:<port>/"
type Answer = Result<Value, String>;
static ASKED: Mutex<Option<HashMap<u64, tokio::sync::oneshot::Sender<Answer>>>> = Mutex::new(None);

pub const PAGES: &str = "cora://localhost/";
const BLANK: &str = "cora://localhost/blank";
const PAGE_JS: &str = include_str!("page.js");
const PRELOAD_JS: &str = include_str!("../../src/preload.js");

/// Tell main.js something (js/electron.js `from`).
pub fn tell(mut msg: Value) {
    msg["ev"] = json!("ui");
    if let Some(e) = ENGINE.get() {
        e.deliver(msg);
    }
}
/// macOS is going down, or Cora was told to end: main.js finishes the recording, then exits. If it
/// has not within half a minute it never will, and Cora must not hold up the logout.
pub fn shut_down() {
    static ONCE: std::sync::Once = std::sync::Once::new();
    ONCE.call_once(|| {
        let limit = std::time::Duration::from_secs(if ENGINE.get().is_some() { 30 } else { 0 });
        std::thread::spawn(move || {
            std::thread::sleep(limit);
            eprintln!("[Cora] did not finish in time; ending");
            unsafe { libc::_exit(1) }
        });
    });
    tell(json!({ "type": "shutdown" }));
}
fn app() -> &'static AppHandle {
    APP.get().expect("the app has started")
}
/// Runs `f` on the main thread and waits for its answer.
fn on_main<T: Send + 'static>(f: impl FnOnce() -> T + Send + 'static) -> Result<T, String> {
    let (tx, rx) = std::sync::mpsc::channel();
    app().run_on_main_thread(move || { let _ = tx.send(f()); }).map_err(|e| e.to_string())?;
    rx.recv().map_err(|e| e.to_string())
}

// ---- what the pages may call ----------------------------------------------------------------
fn id_of(label: &str) -> u64 {
    label.rsplit('-').next().and_then(|n| n.parse().ok()).unwrap_or(0)
}

/// Every channel of preload.js. main.js checks the sender's address before it does anything.
#[tauri::command]
pub async fn cora_invoke(window: WebviewWindow, channel: String, args: Vec<Value>) -> Answer {
    // Only what preload.js offers, as if ipcRenderer were out of the page's reach.
    if !channel.bytes().all(|b| b.is_ascii_lowercase() || b == b'-') || !PRELOAD_JS.contains(&format!("invoke('{channel}'")) {
        return Err("not something a page may ask".into());
    }
    static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);
    let rid = NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let (tx, rx) = tokio::sync::oneshot::channel();
    ASKED.lock().unwrap().get_or_insert_with(HashMap::new).insert(rid, tx);
    let url = window.url().map(|u| u.to_string()).unwrap_or_default();
    tell(json!({ "type": "invoke", "rid": rid, "win": id_of(window.label()), "url": url, "channel": channel, "args": args }));
    rx.await.unwrap_or_else(|_| Err("Cora is quitting".into()))
}

#[tauri::command]
pub fn cora_drag(window: WebviewWindow, zoom: bool) {
    if !zoom {
        let _ = window.start_dragging();
    } else if window.label().starts_with("main-") {
        let _ = if window.is_maximized().unwrap_or(false) { window.unmaximize() } else { window.maximize() };
    }
}

/// cora://localhost/<page>: the recording bar and the call prompt, and nothing else on the disk.
pub fn serve_page(path: &str) -> tauri::http::Response<Vec<u8>> {
    let name = path.trim_start_matches('/');
    let kind = if name.ends_with(".js") { "text/javascript" } else { "text/html" };
    let body = match name {
        "blank" => Some(Vec::new()),
        "floater.html" | "floater.js" | "call-prompt.html" | "call-prompt.js" => UI_DIR.get().and_then(|d| std::fs::read(d.join(name)).ok()),
        _ => None,
    };
    let status = if body.is_some() { 200 } else { 404 };
    tauri::http::Response::builder().status(status).header("Content-Type", format!("{kind}; charset=utf-8")).body(body.unwrap_or_default()).unwrap()
}

fn allowed(url: &str) -> bool {
    url.starts_with(PAGES) || DASHBOARD.get().is_some_and(|d| on_dashboard(d, url)) || url == "about:blank"
}
/// `dashboard` ends in "/". Setup and the classic look are asked for without it.
fn on_dashboard(dashboard: &str, url: &str) -> bool {
    url.starts_with(dashboard) || url == dashboard.trim_end_matches('/')
}
fn open_outside(url: &str) -> Result<(), String> {
    if !(url.starts_with("https://") || url.starts_with("x-apple.systempreferences:")) {
        return Err("only web and System Settings links open outside Cora".into());
    }
    let mut child = std::process::Command::new("/usr/bin/open").arg(url).spawn().map_err(|e| e.to_string())?;
    std::thread::spawn(move || child.wait());
    Ok(())
}

// ---- windows --------------------------------------------------------------------------------------
static LABELS: Mutex<Option<HashMap<u64, String>>> = Mutex::new(None);
fn window(a: &Value) -> Result<WebviewWindow, String> {
    let id = a["win"].as_u64().unwrap_or(0);
    let label = LABELS.lock().unwrap().as_ref().and_then(|m| m.get(&id).cloned()).ok_or("no such window")?;
    app().get_webview_window(&label).ok_or_else(|| "no such window".into())
}
fn create(a: &Value) -> Result<(), String> {
    let id = a["win"].as_u64().unwrap_or(0);
    let panel = a["kind"] == "panel";
    let label = format!("{}-{id}", if panel { "panel" } else { "main" });
    let n = |k: &str| a[k].as_f64();
    let s = |k: &str| a[k].as_str().unwrap_or("").to_string();
    let mut b = WebviewWindowBuilder::new(app(), &label, WebviewUrl::CustomProtocol(BLANK.parse().unwrap()))
        .title(s("title"))
        .inner_size(n("width").unwrap_or(800.0), n("height").unwrap_or(600.0))
        .visible(false)
        .initialization_script(PAGE_JS.replace("/*PRELOAD*/", PRELOAD_JS))
        .on_navigation(|url| {
            let ok = allowed(url.as_str());
            if !ok && url.scheme() == "https" {
                let _ = open_outside(url.as_str());
            }
            ok
        })
        .on_new_window(|url, _| {
            let _ = open_outside(url.as_str());
            NewWindowResponse::Deny
        })
        .on_permission_request(|_, _| PermissionResponse::Deny)
        .on_page_load(move |_, load| {
            if load.event() == PageLoadEvent::Finished && load.url().as_str() != BLANK {
                tell(json!({ "type": "loaded", "win": id }));
            }
        });
    if let (Some(x), Some(y)) = (n("x"), n("y")) {
        b = b.position(x, y);
    }
    b = if panel {
        b.decorations(false).transparent(true).resizable(false).always_on_top(true).skip_taskbar(true).focused(false).accept_first_mouse(true)
    } else {
        let l = &a["lights"];
        b.min_inner_size(n("minWidth").unwrap_or(0.0), n("minHeight").unwrap_or(0.0))
            .title_bar_style(tauri::TitleBarStyle::Overlay)
            .hidden_title(true)
            .traffic_light_position(LogicalPosition::new(l["x"].as_f64().unwrap_or(16.0), l["y"].as_f64().unwrap_or(17.0)))
    };
    if panel { mac::next_window_is_panel(); }
    let w = b.build().map_err(|e| e.to_string())?;
    LABELS.lock().unwrap().get_or_insert_with(HashMap::new).insert(id, label);
    for c in a["cookies"].as_array().into_iter().flatten() {
        // The domain must be explicit: without one macOS drops the cookie silently.
        let part = |k: &str| c[k].as_str().unwrap_or("").to_string();
        w.set_cookie(Cookie::build((part("name"), part("value"))).domain(part("host")).path("/").http_only(true).same_site(SameSite::Strict).build()).map_err(|e| e.to_string())?;
    }
    let show = a["show"] == true;
    let native = w.clone();
    on_main(move || {
        let _ = native.with_webview(|v| mac::answer_page_dialogs(v.inner()));
        if panel {
            if let Ok(ns) = native.ns_window() {
                mac::make_panel(ns);
            }
        }
        if show {
            let _ = native.show();
            let _ = native.set_focus();
        }
    })
}

/// Windows close only when main.js says so; it hides the main one instead.
pub fn on_window_event(label: &str, event: &tauri::WindowEvent) {
    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
        api.prevent_close();
        tell(json!({ "type": "close", "win": id_of(label) }));
    }
}

// ---- menus --------------------------------------------------------------------------------------------
fn items(list: &Value) -> tauri::Result<Vec<Box<dyn IsMenuItem<Wry>>>> {
    let mut out: Vec<Box<dyn IsMenuItem<Wry>>> = Vec::new();
    for it in list.as_array().into_iter().flatten() {
        let (id, label, on) = (it["id"].as_str().unwrap_or(""), it["label"].as_str().unwrap_or(""), it["enabled"] != false);
        out.push(match it["type"].as_str() {
            Some("separator") => Box::new(PredefinedMenuItem::separator(app())?),
            Some("check") => Box::new(CheckMenuItem::with_id(app(), id, label, on, it["checked"] == true, None::<&str>)?),
            Some("submenu") => {
                let inner = items(&it["items"])?;
                Box::new(Submenu::with_items(app(), label, on, &inner.iter().map(|b| b.as_ref()).collect::<Vec<_>>())?)
            }
            _ => Box::new(MenuItem::with_id(app(), id, label, on, None::<&str>)?),
        });
    }
    Ok(out)
}
fn menu(list: &Value) -> Result<Menu<Wry>, String> {
    let inner = items(list).map_err(|e| e.to_string())?;
    Menu::with_items(app(), &inner.iter().map(|b| b.as_ref()).collect::<Vec<_>>()).map_err(|e| e.to_string())
}

// ---- the calls -----------------------------------------------------------------------------------------
pub fn op(op: &str, a: &Value) -> Answer {
    let s = |k: &str| a[k].as_str().unwrap_or("").to_string();
    let n = |k: &str| a[k].as_f64().unwrap_or(0.0);
    let e = |e: tauri::Error| e.to_string();
    let reply = a["reply"].as_u64().unwrap_or(0);
    match op {
        "boot" => return Ok(BOOT.get().cloned().unwrap_or(Value::Null)),
        "umask" => { unsafe { libc::umask(a["mask"].as_u64().unwrap_or(0o077) as libc::mode_t) }; }
        "dock" => {
            let on = a["visible"] == true;
            app().set_activation_policy(if on { tauri::ActivationPolicy::Regular } else { tauri::ActivationPolicy::Accessory }).map_err(e)?;
        }
        "login.get" => return Ok(json!(mac::login_item())),
        "login.set" => mac::set_login_item(a["on"] == true)?,
        "metrics" => return Ok(mac::metrics()),
        "exit" => {
            // Closing the event loop can be held up by an open menu or dialog.
            let code = a["code"].as_i64().unwrap_or(0) as i32;
            std::thread::spawn(move || { std::thread::sleep(std::time::Duration::from_secs(2)); unsafe { libc::_exit(code) } });
            app().exit(code);
        }
        "relaunch" => {
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let bundle = exe.ancestors().find(|p| p.extension().is_some_and(|x| x == "app")).ok_or("not an app bundle")?;
            std::process::Command::new("/bin/sh").args(["-c", "while kill -0 \"$0\" 2>/dev/null; do sleep 0.2; done; exec /usr/bin/open \"$1\""])
                .arg(std::process::id().to_string()).arg(bundle).spawn().map_err(|e| e.to_string())?;
        }

        "win.create" => create(a)?,
        "win.load" => {
            let url = s("url");
            if !allowed(&url) { return Err("not one of Cora's pages".into()); }
            window(a)?.navigate(url.parse().map_err(|_| "bad address")?).map_err(e)?;
        }
        "win.send" => {
            let (channel, args) = (s("channel"), a["args"].to_string());
            window(a)?.with_webview(move |v| mac::deliver(v.inner(), &channel, &args)).map_err(e)?;
        }
        "win.run" => window(a)?.eval_with_callback(s("code"), move |v| {
            tell(json!({ "type": "reply", "id": reply, "value": serde_json::from_str::<Value>(&v).unwrap_or(Value::Null) }));
        }).map_err(e)?,
        "win.show" => window(a)?.show().map_err(e)?,
        "win.showInactive" => {
            let w = window(a)?;
            on_main(move || if let Ok(ns) = w.ns_window() { mac::show_behind(ns) })?;
        }
        "win.hide" => window(a)?.hide().map_err(e)?,
        "win.focus" => window(a)?.set_focus().map_err(e)?,
        "win.size" => {
            let (w, width, height) = (window(a)?, n("width"), n("height"));
            on_main(move || if let Ok(ns) = w.ns_window() { mac::resize(ns, width, height) })?;
        }
        "win.bounds" => {
            let w = window(a)?;
            w.set_size(LogicalSize::new(n("width"), n("height"))).map_err(e)?;
            w.set_position(LogicalPosition::new(n("x"), n("y"))).map_err(e)?;
        }
        "win.destroy" => {
            let w = window(a)?;
            LABELS.lock().unwrap().as_mut().map(|m| m.remove(&a["win"].as_u64().unwrap_or(0)));
            let native = w.clone();
            on_main(move || {
                if native.label().starts_with("panel-") {
                    if let Ok(ns) = native.ns_window() { mac::put_away(ns); }
                }
                native.destroy()
            })?.map_err(e)?;
        }

        "menu.popup" => {
            // Not waited for: the main thread stays in the menu until it closes.
            let (w, list) = (window(a)?, a["items"].clone());
            mac::later_on_main(move || if let Ok(m) = menu(&list) { let _ = w.popup_menu(&m); });
        }
        "tray.create" => {
            let icon = PathBuf::from(s("icon"));
            let sharp = icon.with_file_name(format!("{}@2x.png", icon.file_stem().and_then(|n| n.to_str()).unwrap_or("")));
            let image = tauri::image::Image::from_path(if sharp.exists() { sharp } else { icon }).map_err(e)?;
            tauri::tray::TrayIconBuilder::with_id("cora").icon(image).icon_as_template(true).build(app()).map_err(e)?;
        }
        // Not waited for either: an open menu must not hold up a recording.
        "tray.tip" => {
            let text = s("text");
            app().run_on_main_thread(move || if let Some(t) = app().tray_by_id("cora") { let _ = t.set_tooltip(Some(text)); }).map_err(e)?;
        }
        "tray.menu" => {
            let list = a["items"].clone();
            app().run_on_main_thread(move || if let (Some(t), Ok(m)) = (app().tray_by_id("cora"), menu(&list)) { let _ = t.set_menu(Some(m)); }).map_err(e)?;
        }

        "notify" => mac::notify(s("id"), s("title"), s("body"), a["action"].as_str().map(String::from)),
        "answer" => {
            let tx = ASKED.lock().unwrap().as_mut().and_then(|m| m.remove(&a["rid"].as_u64().unwrap_or(0)));
            if let Some(tx) = tx {
                let _ = tx.send(if a["ok"] == true { Ok(a["value"].clone()) } else { Err(a["value"].as_str().unwrap_or("failed").to_string()) });
            }
        }
        "cursor" => { let (x, y) = mac::cursor(); return Ok(json!({ "x": x, "y": y })); }
        "displays" => return Ok(mac::displays().into_iter().map(|(x, y, w, h)| json!({ "x": x, "y": y, "width": w, "height": h })).collect()),
        "dialog.error" => {
            let (title, body) = (s("title"), s("body"));
            on_main(move || mac::alert(&title, &body, &["OK"], None))?;
        }
        "dialog.save" => {
            let (title, folder, name) = (s("title"), s("folder"), s("name"));
            app().run_on_main_thread(move || tell(json!({ "type": "reply", "id": reply, "value": mac::save_panel(&title, &folder, &name) }))).map_err(e)?;
        }
        "tcc.accessibility" => return Ok(json!(mac::accessibility())),
        "tcc.status" => return Ok(json!(mac::media_status(&s("kind")))),
        "tcc.askMicrophone" => mac::ask_microphone(move |ok| tell(json!({ "type": "reply", "id": reply, "value": ok }))),
        "open" => open_outside(&s("url"))?,
        _ => return Err(format!("unknown call ui.{op}")),
    }
    Ok(Value::Null)
}

#[cfg(test)]
mod tests {
    use super::on_dashboard;

    #[test]
    fn setup_and_both_looks_open_and_nothing_else_does() {
        let d = "http://127.0.0.1:8765/";
        for page in ["http://127.0.0.1:8765", "http://127.0.0.1:8765/", "http://127.0.0.1:8765/v2/"] {
            assert!(on_dashboard(d, page), "{page}");
        }
        for other in ["http://127.0.0.1:87650", "http://127.0.0.1:8765.example.com/", "http://127.0.0.1:8765@example.com", "http://127.0.0.1:876", "https://example.com/"] {
            assert!(!on_dashboard(d, other), "{other}");
        }
    }
}

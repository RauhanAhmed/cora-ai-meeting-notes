// Cora's desktop shell. The app itself is src/main.js and src/main/*, shared with the Electron
// shell and run here by macOS's own JavaScriptCore (jsc); js/electron.js and ui.rs stand in for Electron.
mod jsc;
mod mac;
#[cfg(any(debug_assertions, feature = "test-door"))]
mod test_door;
mod ui;

use serde_json::json;
use std::path::{Path, PathBuf};
use tauri::ipc::CapabilityBuilder;
use tauri::{Manager, RunEvent};

/// The identity used while this shell is tested beside the released app: own port and data.
const TEST_IDENTITY: &str = "ai.cora.lite";

/// An app bundle only ever runs the code inside it; a plain `cargo run` uses the checkout.
fn code_root(resources: Option<&Path>) -> PathBuf {
    match resources.map(|r| r.join("app")) {
        Some(root) => root,
        None => Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf(),
    }
}

/// `kill` and Ctrl-C end Cora as a macOS shutdown does: the recording is finished first.
fn watch_signals() {
    static PIPE: std::sync::OnceLock<i32> = std::sync::OnceLock::new();
    extern "C" fn wake(_: libc::c_int) {
        if let Some(fd) = PIPE.get() {
            unsafe { libc::write(*fd, [0u8].as_ptr().cast(), 1) };
        }
    }
    let mut fds = [0i32; 2];
    unsafe {
        if libc::pipe(fds.as_mut_ptr()) != 0 { return; }
        for fd in fds { libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC); }
        let _ = PIPE.set(fds[1]);
        libc::signal(libc::SIGTERM, wake as *const () as libc::sighandler_t);
        libc::signal(libc::SIGINT, wake as *const () as libc::sighandler_t);
    }
    std::thread::spawn(move || {
        let mut b = [0u8; 1];
        while unsafe { libc::read(fds[0], b.as_mut_ptr().cast(), 1) } > 0 {
            ui::shut_down();
        }
    });
}

pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![ui::cora_invoke, ui::cora_drag])
        .register_uri_scheme_protocol("cora", |_, request| ui::serve_page(request.uri().path()))
        .on_window_event(|window, event| ui::on_window_event(window.label(), event))
        .on_menu_event(|_, event| ui::tell(json!({ "type": "menu", "id": event.id().as_ref() })))
        .setup(|app| {
            let handle = app.handle().clone();
            let info = app.package_info();
            let home = app.path().home_dir()?;
            let exe = std::env::current_exe()?;
            let packaged = exe.ancestors().any(|p| p.extension().is_some_and(|x| x == "app"));
            let resources = app.path().resource_dir().ok().filter(|_| packaged);
            let root = code_root(resources.as_deref());
            if app.config().identifier == TEST_IDENTITY {
                if std::env::var_os("VOICECOACH_PORT").is_none() { std::env::set_var("VOICECOACH_PORT", "8775"); }
                if std::env::var_os("VOICECOACH_DATA_DIR").is_none() { std::env::set_var("VOICECOACH_DATA_DIR", home.join("Library/Application Support/Cora Lite")); }
            }
            std::env::set_var("CORA_APP_PID", std::process::id().to_string()); // the helpers end when this process does
            let port: u16 = std::env::var("VOICECOACH_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(8765);
            let dashboard = format!("http://127.0.0.1:{port}/");
            app.add_capability(CapabilityBuilder::new("cora-pages").windows(["main-*", "panel-*"])
                .remote(format!("{dashboard}*")).remote(format!("{}*", ui::PAGES))
                .permission("allow-cora-invoke").permission("allow-cora-drag"))?;
            let user_data = std::env::var_os("CORA_USER_DATA").map(PathBuf::from).unwrap_or(app.path().data_dir()?.join(&info.name)); // where the Electron app keeps it
            std::fs::create_dir_all(&user_data)?;
            let _ = ui::UI_DIR.set(root.join("src/ui"));
            let _ = ui::DASHBOARD.set(dashboard);
            let _ = ui::APP.set(handle);
            let _ = ui::BOOT.set(json!({
                "name": info.name, "version": info.version.to_string(), "packaged": packaged, "pid": std::process::id(),
                "resources": resources.unwrap_or_else(|| root.clone()), "exe": exe, "userData": user_data,
                "downloads": app.path().download_dir()?, "home": home, "uiDir": root.join("src/ui"),
                "systemVersion": mac::sysctl_string(c"kern.osproductversion"), "translated": mac::translated(),
                "openedAtLogin": mac::opened_at_login(),
                "env": std::env::vars_os().filter_map(|(k, v)| Some((k.into_string().ok()?, v.into_string().ok()?))).collect::<std::collections::HashMap<_, _>>(),
            }));
            mac::watch_system();
            mac::start_notifications();
            watch_signals();
            #[cfg(any(debug_assertions, feature = "test-door"))]
            test_door::open();
            let engine = jsc::Engine::start();
            let _ = ui::ENGINE.set(engine.clone());
            std::thread::spawn(move || {
                if let Err(e) = engine.boot(&root) {
                    eprintln!("[Cora] could not start: {e}");
                    let _ = ui::op("dialog.error", &json!({ "title": "Cora could not start", "body": e }));
                    let _ = ui::op("exit", &json!({ "code": 1 }));
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Cora")
        .run(|_, event| match event {
            RunEvent::ExitRequested { code: None, api, .. } => api.prevent_exit(), // no window left is the normal state
            RunEvent::Reopen { .. } => ui::tell(json!({ "type": "activate" })),
            _ => {}
        });
}

// Embedded JavaScriptCore engine that runs the shared Node-style modules unchanged.
// JSC contexts are not thread-safe: one dedicated thread owns the context and every
// call into it is sent to that thread.
pub mod ffi;
pub mod host;

use ffi::*;
use std::sync::mpsc::{channel, Sender};

pub enum Job {
    Eval(String, Sender<Result<String, String>>),
    /// JSON message from any thread, handed to the JS-side `__deliver`.
    Deliver(String),
}

/// Handle to the JS thread. Cheap to clone.
#[derive(Clone)]
pub struct Engine {
    tx: Sender<Job>,
}

impl Engine {
    /// Start a JSC context on its own thread.
    pub fn start() -> Engine {
        let (tx, rx) = channel::<Job>();
        let tx_for_host = tx.clone();
        std::thread::Builder::new()
            .name("cora-js".into())
            .spawn(move || unsafe {
                let ctx = JSGlobalContextCreate(std::ptr::null());
                host::install(tx_for_host.clone());
                register_host(ctx);
                report_lost_rejections(ctx);
                for job in rx {
                    match job {
                        Job::Eval(src, reply) => {
                            let _ = reply.send(eval(ctx, &src));
                        }
                        Job::Deliver(json) => deliver(ctx, &json, &tx_for_host),
                    }
                }
                JSGlobalContextRelease(ctx);
            })
            .expect("spawn js thread");
        Engine { tx }
    }

    /// Hand a message to the JS side without waiting for it.
    pub fn deliver(&self, msg: serde_json::Value) {
        let _ = self.tx.send(Job::Deliver(msg.to_string()));
    }

    /// Run Cora's main process, src/main.js, with js/electron.js as its `electron`.
    pub fn boot(&self, root: &std::path::Path) -> Result<(), String> {
        let js = root.join("src-tauri/js");
        self.eval(&format!("globalThis.__LIB = {:?};", js.join("lib")))?;
        self.eval(include_str!("../../js/node-shim.js"))?;
        self.eval(&format!("globalThis.__electron = require({:?}); require({:?}); 0", js.join("electron.js"), root.join("src/main.js")))?;
        Ok(())
    }

    /// Evaluate a script and return the result as a string (or the exception text).
    pub fn eval(&self, src: &str) -> Result<String, String> {
        let (rtx, rrx) = channel();
        self.tx.send(Job::Eval(src.to_string(), rtx)).map_err(|e| e.to_string())?;
        rrx.recv().map_err(|e| e.to_string())?
    }
}

unsafe fn to_rust_string(ctx: JSContextRef, v: JSValueRef) -> String {
    let s = JSValueToStringCopy(ctx, v, std::ptr::null_mut());
    let out = js_to_string(s);
    JSStringRelease(s);
    out
}

/// `__host(op, json)` -> JSON string {"ok":...} | {"err":"..."}; always synchronous.
unsafe extern "C" fn host_cb(
    ctx: JSContextRef,
    _f: JSObjectRef,
    _this: JSObjectRef,
    argc: usize,
    argv: *const JSValueRef,
    _exc: *mut JSValueRef,
) -> JSValueRef {
    let arg = |i: usize| if i < argc { to_rust_string(ctx, *argv.add(i)) } else { String::new() };
    let op = arg(0);
    let json: serde_json::Value = serde_json::from_str(&arg(1)).unwrap_or(serde_json::Value::Null);
    let out = host::sync_op(&op, &json).to_string();
    let js = JSStringCreateWithUTF8CString(cstr(&out).as_ptr());
    let v = JSValueMakeString(ctx, js);
    JSStringRelease(js);
    v
}

/// A promise that failed with nobody listening is logged, as Node does. JavaScriptCore has the
/// hook but no public header for it, so it is looked up; without it only the log line is missing.
unsafe fn report_lost_rejections(ctx: JSGlobalContextRef) {
    type Set = unsafe extern "C" fn(JSGlobalContextRef, JSObjectRef, *mut JSValueRef);
    unsafe extern "C" fn lost(ctx: JSContextRef, _f: JSObjectRef, _t: JSObjectRef, argc: usize, argv: *const JSValueRef, _e: *mut JSValueRef) -> JSValueRef {
        let global = JSContextGetGlobalObject(ctx);
        let name = JSStringCreateWithUTF8CString(cstr("__lost").as_ptr());
        if argc > 1 {
            JSObjectSetProperty(ctx, global, name, *argv.add(1) as JSObjectRef, 0, std::ptr::null_mut());
        }
        JSStringRelease(name);
        let _ = eval(ctx as JSGlobalContextRef, "console.error('[Cora] unhandled:', (__lost && __lost.stack) || __lost)");
        std::ptr::null()
    }
    let set = libc::dlsym(libc::RTLD_DEFAULT, c"JSGlobalContextSetUnhandledRejectionCallback".as_ptr());
    if !set.is_null() {
        let name = JSStringCreateWithUTF8CString(cstr("lost").as_ptr());
        let f = JSObjectMakeFunctionWithCallback(ctx, name, lost);
        JSStringRelease(name);
        std::mem::transmute::<*mut libc::c_void, Set>(set)(ctx, f, std::ptr::null_mut());
    }
}

unsafe fn register_host(ctx: JSGlobalContextRef) {
    let global = JSContextGetGlobalObject(ctx);
    let name = JSStringCreateWithUTF8CString(cstr("__host").as_ptr());
    let f = JSObjectMakeFunctionWithCallback(ctx, name, host_cb);
    JSObjectSetProperty(ctx, global, name, f, 0, std::ptr::null_mut());
    JSStringRelease(name);
}

/// Hand a message to `__deliver` on the JS side. Child "ended" messages are turned into exit
/// events here, on the JS thread, where the child table lives.
unsafe fn deliver(ctx: JSGlobalContextRef, json: &str, _tx: &Sender<Job>) {
    let v: serde_json::Value = serde_json::from_str(json).unwrap_or(serde_json::Value::Null);
    let msg = if v.get("ev").and_then(|e| e.as_str()) == Some("ended") {
        match v.get("id").and_then(|i| i.as_u64()).and_then(host::reap) {
            Some(exit) => exit.to_string(),
            None => return,
        }
    } else {
        json.to_string()
    };
    // As text for JSON.parse: read as source, a "__proto__" key from a page would mean something else.
    let msg = serde_json::to_string(&msg).unwrap_or_default().replace('\u{2028}', "\\u2028").replace('\u{2029}', "\\u2029");
    if let Err(e) = eval(ctx, &format!("if (typeof __deliver === 'function') __deliver(JSON.parse({msg}));")) {
        eprintln!("[js] uncaught: {e}");
    }
}

unsafe fn eval(ctx: JSGlobalContextRef, src: &str) -> Result<String, String> {
    let script = JSStringCreateWithUTF8CString(cstr(src).as_ptr());
    let mut exc: JSValueRef = std::ptr::null();
    let v = JSEvaluateScript(ctx, script, std::ptr::null_mut(), std::ptr::null_mut(), 1, &mut exc);
    JSStringRelease(script);
    if !exc.is_null() {
        let s = JSValueToStringCopy(ctx, exc, std::ptr::null_mut());
        let msg = js_to_string(s);
        JSStringRelease(s);
        return Err(msg);
    }
    let s = JSValueToStringCopy(ctx, v, std::ptr::null_mut());
    let out = js_to_string(s);
    JSStringRelease(s);
    Ok(out)
}

/// Boot the engine with the Node-surface shim, then run one shared test suite file.
/// The result slot is process-wide, so suite runs are serialized (cargo runs tests in parallel).
static SUITE_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

pub fn run_suite(engine: &Engine, lib_dir: &str, file: &str) -> Result<String, String> {
    static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);
    let id = format!("run{}", NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst));
    let shim = include_str!("../../js/node-shim.js");
    engine.eval(&format!("globalThis.__LIB = {:?};", lib_dir))?;
    engine.eval(shim).map_err(|e| format!("shim: {e}"))?;
    if std::env::var("CORA_TRACE").is_ok() {
        engine.eval("globalThis.__TRACE = true;")?;
    }
    engine.eval(&format!(
        "(async () => {{ const report = (text) => __host('result', JSON.stringify({{id: {id:?}, text: JSON.stringify(text)}})); try {{ require({file:?}); const r = await require('node:test').run((m) => __host('log', JSON.stringify({{level: 'test', text: m}}))); report(r); }} catch (e) {{ report({{error: String(e && e.stack || e)}}); }} }})();"
    )).map_err(|e| format!("start: {e}"))?;
    for _ in 0..1200 {
        if let Some(r) = host::RESULTS.lock().unwrap().get_or_insert_with(Default::default).remove(&id) {
            return Ok(r);
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    Err("suite did not finish".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_processing_queue_suite_runs_in_engine() {
        let repo = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
        let e = Engine::start();
        let lib = format!("{}/js/lib", env!("CARGO_MANIFEST_DIR"));
        let r = run_suite(&e, &lib, &format!("{}/test/js/processing-queue.test.js", repo.display())).unwrap();
        println!("{r}");
        assert!(r.contains("\"fail\":0"), "{r}");
    }

    /// Every shared suite named in the brief, one engine per suite, against the same files Node runs.
    #[test]
    fn shared_suites_report_per_suite() {
        let repo = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
        let lib = format!("{}/js/lib", env!("CARGO_MANIFEST_DIR"));
        let suites = ["capture-helper", "recording-session", "processing-queue", "live-transcript", "call-detection",
            "call-prompt-state", "menu-bar", "recording-bar", "updater", "update-install", "permissions", "main-log"];
        for name in suites {
            let e = Engine::start();
            let file = format!("{}/test/js/{}.test.js", repo.display(), name);
            let r = run_suite(&e, &lib, &file).unwrap_or_else(|e| format!("{{\"harness\":\"{e}\"}}"));
            println!("SUITE {name} {r}");
            assert!(r.contains("\"fail\":0"), "{name}: {r}");
        }
    }

    #[test]
    fn evaluates_and_reports_exceptions() {
        let e = Engine::start();
        assert_eq!(e.eval("1 + 2").unwrap(), "3");
        assert!(e.eval("throw new Error('boom')").unwrap_err().contains("boom"));
    }

    #[test]
    fn promise_jobs_drain_after_eval() {
        // Probe: does JSC run microtasks at the end of JSEvaluateScript?
        let e = Engine::start();
        assert_eq!(e.eval("var r = 'pending'; Promise.resolve(7).then(v => { r = 'got ' + v; }); r").unwrap(), "pending");
        assert_eq!(e.eval("r").unwrap(), "got 7");
    }
}

#[cfg(test)]
mod debug_tests {
    #[test]
    fn debug_suite_from_env() {
        let Ok(file) = std::env::var("CORA_DEBUG_SUITE") else { return };
        let lib = format!("{}/js/lib", env!("CARGO_MANIFEST_DIR"));
        let e = super::Engine::start();
        let r = super::run_suite(&e, &lib, &file).unwrap_or_else(|e| e);
        println!("DEBUG {r}");
    }
}

#[cfg(test)]
mod host_tests {
    use super::*;

    /// Runs `body` (an async function's body) in a fresh engine and returns what it returned, as JSON.
    fn js(body: &str) -> String {
        let dir = std::env::temp_dir().join(format!("cora-host-{}-{:?}", std::process::id(), std::thread::current().id()).replace(['(', ')'], ""));
        std::fs::create_dir_all(&dir).unwrap();
        let file = dir.join("case.js");
        std::fs::write(&file, format!("require('node:test')('case', async () => {{ const r = await (async () => {{ {body} }})(); throw new Error('=' + JSON.stringify(r)); }});")).unwrap();
        let out = run_suite(&Engine::start(), &format!("{}/js/lib", env!("CARGO_MANIFEST_DIR")), file.to_str().unwrap()).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        let v: serde_json::Value = serde_json::from_str(&out).unwrap();
        v["failures"][0]["error"].as_str().unwrap_or(&out).trim_start_matches('=').to_string()
    }

    #[test]
    fn a_large_file_is_hashed_and_copied_without_passing_through_js() {
        assert_eq!(js("const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'); const { pipeline } = require('stream/promises'); \
                       const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cora-big-')), a = path.join(dir, 'a'), b = path.join(dir, 'b'); \
                       await new Promise(r => require('child_process').spawn('/bin/sh', ['-c', 'head -c 60000000 /dev/zero > ' + a]).on('close', r)); \
                       const t = Date.now(); await pipeline(fs.createReadStream(a), fs.createWriteStream(b, { mode: 0o600 })); \
                       const h = crypto.createHash('sha256'); await pipeline(fs.createReadStream(b), h); const quick = Date.now() - t < 20000; \
                       const out = [h.digest('hex').slice(0, 12), fs.statSync(b).size, (fs.statSync(b).mode & 0o777).toString(8), quick, fs.existsSync(a)]; fs.rmSync(dir, { recursive: true }); return out.join(' ');"),
            "\"1dd28892ddb4 60000000 600 true true\"");
    }

    #[test]
    fn file_errors_carry_their_code() {
        assert_eq!(js("const fs = require('fs'); const c = f => { try { f(); return 'none'; } catch (e) { return e.code; } }; \
                       return [c(() => fs.readFileSync('/nope/x')), c(() => fs.writeFileSync('/System/x', 'x')), c(() => fs.readFileSync('/tmp'))].join(' ');"), "\"ENOENT EPERM EISDIR\"");
    }

    #[test]
    fn timers_fire_by_deadline_then_in_the_order_they_were_set() {
        assert_eq!(js("const o = []; setTimeout(() => o.push('late'), 60); for (let i = 0; i < 50; i++) setTimeout(() => o.push(i), 20); \
                       const gone = setTimeout(() => o.push('cleared'), 30); clearTimeout(gone); await new Promise(r => setTimeout(r, 120)); \
                       return o.length === 51 && o.slice(0, 50).every((v, i) => v === i) && o[50];"), "\"late\"");
    }

    #[test]
    fn a_child_ends_with_exit_then_close_after_all_its_output() {
        assert_eq!(js("const { spawn } = require('child_process'); const c = spawn('/bin/sh', ['-c', 'exit 3']); const o = []; let n = 0; \
                       const big = spawn('/bin/sh', ['-c', 'head -c 300000 /dev/zero | tr \"\\\\\\\\0\" x']); big.stdout.on('data', d => { n += d.length; }); \
                       c.on('exit', code => o.push('exit' + code)); c.stdout.on('end', () => o.push('end')); \
                       await Promise.all([new Promise(r => c.on('close', code => { o.push('close' + code); r(); })), new Promise(r => big.on('close', r))]); \
                       return [o.join(), n];"), "[\"exit3,end,close3\",300000]");
    }

    #[test]
    fn hindi_split_between_two_reads_stays_whole() {
        assert_eq!(js("const c = require('child_process').spawn('/bin/sh', ['-c', \"printf '\\\\340\\\\244'; sleep 0.2; printf '\\\\250 ok'\"]); let s = ''; \
                       c.stdout.setEncoding('utf8'); c.stdout.on('data', d => { s += d; }); await new Promise(r => c.on('close', r)); return s;"), "\"न ok\"");
    }

    #[test]
    fn a_killed_child_reports_its_signal() {
        assert_eq!(js("const c = require('child_process').spawn('/bin/sleep', ['30']); setTimeout(() => c.kill(), 20); \
                       return new Promise(r => c.on('close', (code, sig) => r([code, sig])));"), "[null,\"SIGTERM\"]");
    }
}

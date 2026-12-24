// Embedded JavaScriptCore engine that runs the shared Node-style modules unchanged.
// JSC contexts are not thread-safe: one dedicated thread owns the context and every
// call into it is sent to that thread.
pub mod ffi;

use ffi::*;
use std::sync::mpsc::{channel, Sender};

pub enum Job {
    Eval(String, Sender<Result<String, String>>),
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
        std::thread::Builder::new()
            .name("cora-js".into())
            .spawn(move || unsafe {
                let ctx = JSGlobalContextCreate(std::ptr::null());
                for job in rx {
                    match job {
                        Job::Eval(src, reply) => {
                            let _ = reply.send(eval(ctx, &src));
                        }
                    }
                }
                JSGlobalContextRelease(ctx);
            })
            .expect("spawn js thread");
        Engine { tx }
    }

    /// Evaluate a script and return the result as a string (or the exception text).
    pub fn eval(&self, src: &str) -> Result<String, String> {
        let (rtx, rrx) = channel();
        self.tx.send(Job::Eval(src.to_string(), rtx)).map_err(|e| e.to_string())?;
        rrx.recv().map_err(|e| e.to_string())?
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

#[cfg(test)]
mod tests {
    use super::*;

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

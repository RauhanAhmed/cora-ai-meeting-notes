// Minimal raw bindings to the JavaScriptCore C API shipped with macOS (no bundled engine).
#![allow(non_camel_case_types, dead_code)]
use std::os::raw::{c_char, c_double, c_uint};

pub type JSContextRef = *const std::ffi::c_void;
pub type JSGlobalContextRef = *mut std::ffi::c_void;
pub type JSObjectRef = *mut std::ffi::c_void;
pub type JSValueRef = *const std::ffi::c_void;
pub type JSStringRef = *mut std::ffi::c_void;
pub type JSClassRef = *const std::ffi::c_void;

pub type JSObjectCallAsFunctionCallback = unsafe extern "C" fn(
    ctx: JSContextRef,
    function: JSObjectRef,
    this: JSObjectRef,
    argc: usize,
    argv: *const JSValueRef,
    exception: *mut JSValueRef,
) -> JSValueRef;

#[link(name = "JavaScriptCore", kind = "framework")]
extern "C" {
    pub fn JSGlobalContextCreate(class: JSClassRef) -> JSGlobalContextRef;
    pub fn JSGlobalContextRelease(ctx: JSGlobalContextRef);
    pub fn JSContextGetGlobalObject(ctx: JSContextRef) -> JSObjectRef;
    pub fn JSEvaluateScript(
        ctx: JSContextRef,
        script: JSStringRef,
        this: JSObjectRef,
        source_url: JSStringRef,
        line: i32,
        exception: *mut JSValueRef,
    ) -> JSValueRef;
    pub fn JSStringCreateWithUTF8CString(s: *const c_char) -> JSStringRef;
    pub fn JSStringRelease(s: JSStringRef);
    pub fn JSStringGetMaximumUTF8CStringSize(s: JSStringRef) -> usize;
    pub fn JSStringGetUTF8CString(s: JSStringRef, buf: *mut c_char, size: usize) -> usize;
    pub fn JSObjectMakeFunctionWithCallback(
        ctx: JSContextRef,
        name: JSStringRef,
        cb: JSObjectCallAsFunctionCallback,
    ) -> JSObjectRef;
    pub fn JSObjectSetProperty(
        ctx: JSContextRef,
        obj: JSObjectRef,
        name: JSStringRef,
        value: JSValueRef,
        attrs: c_uint,
        exception: *mut JSValueRef,
    );
    pub fn JSValueMakeString(ctx: JSContextRef, s: JSStringRef) -> JSValueRef;
    pub fn JSValueMakeNumber(ctx: JSContextRef, n: c_double) -> JSValueRef;
    pub fn JSValueMakeUndefined(ctx: JSContextRef) -> JSValueRef;
    pub fn JSValueToNumber(ctx: JSContextRef, v: JSValueRef, exception: *mut JSValueRef) -> c_double;
    pub fn JSValueToStringCopy(ctx: JSContextRef, v: JSValueRef, exception: *mut JSValueRef) -> JSStringRef;
    pub fn JSValueIsUndefined(ctx: JSContextRef, v: JSValueRef) -> bool;
}

/// Convert a JS string to a Rust String and release it.
pub unsafe fn js_to_string(s: JSStringRef) -> String {
    let max = JSStringGetMaximumUTF8CStringSize(s);
    let mut buf = vec![0u8; max];
    let n = JSStringGetUTF8CString(s, buf.as_mut_ptr() as *mut c_char, max);
    buf.truncate(n.saturating_sub(1));
    String::from_utf8_lossy(&buf).into_owned()
}

/// Make a JS string from a Rust &str (caller releases).
pub fn cstr(s: &str) -> std::ffi::CString {
    std::ffi::CString::new(s.replace('\0', "")).unwrap()
}

// The macOS calls Tauri has no API for: permissions, login item, notifications, dialogs, the
// recording bar's panel class, and quitting.
use block2::RcBlock;
use objc2::rc::Retained;
use objc2::runtime::{AnyClass, AnyObject, Bool, Imp, Sel};
use objc2::{class, define_class, msg_send, sel, MainThreadMarker, MainThreadOnly};
use objc2_app_kit::*;
use objc2_foundation::*;
use objc2_user_notifications::*;
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, Ordering};

use crate::ui::tell;

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    fn AXIsProcessTrusted() -> bool;
}
#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGPreflightScreenCaptureAccess() -> bool;
}
#[link(name = "AVFoundation", kind = "framework")]
extern "C" {}
#[link(name = "ServiceManagement", kind = "framework")]
extern "C" {}

// ---- permissions ------------------------------------------------------------------------
pub fn accessibility() -> bool {
    unsafe { AXIsProcessTrusted() }
}

/// Electron's getMediaAccessStatus words.
pub fn media_status(kind: &str) -> &'static str {
    if kind == "screen" {
        return if unsafe { CGPreflightScreenCaptureAccess() } { "granted" } else { "not-determined" };
    }
    let status: isize = unsafe { msg_send![class!(AVCaptureDevice), authorizationStatusForMediaType: ns_string!("soun")] };
    ["not-determined", "restricted", "denied", "granted"].get(status as usize).copied().unwrap_or("unknown")
}

pub fn ask_microphone(done: impl Fn(bool) + 'static) {
    let block = RcBlock::new(move |ok: Bool| done(ok.as_bool()));
    unsafe { msg_send![class!(AVCaptureDevice), requestAccessForMediaType: ns_string!("soun"), completionHandler: &*block] }
}

// ---- login item ---------------------------------------------------------------------------
fn login_service() -> Option<Retained<AnyObject>> {
    unsafe { msg_send![class!(SMAppService), mainAppService] }
}
pub fn login_item() -> bool {
    login_service().is_some_and(|s| { let status: isize = unsafe { msg_send![&s, status] }; status == 1 })
}
pub fn set_login_item(on: bool) -> Result<(), String> {
    let s = login_service().ok_or("login items are not available")?;
    let mut error: *mut NSError = std::ptr::null_mut();
    let ok: bool = unsafe { if on { msg_send![&s, registerAndReturnError: &mut error] } else { msg_send![&s, unregisterAndReturnError: &mut error] } };
    if ok || !on { Ok(()) } else { Err(unsafe { error.as_ref() }.map(|e| e.localizedDescription().to_string()).unwrap_or_default()) }
}
/// Only answers while the app finishes launching, when the launch event is still current.
pub fn opened_at_login() -> bool {
    let code = |s: &[u8; 4]| u32::from_be_bytes(*s);
    unsafe {
        let manager: Retained<AnyObject> = msg_send![class!(NSAppleEventManager), sharedAppleEventManager];
        let event: Option<Retained<AnyObject>> = msg_send![&manager, currentAppleEvent];
        let Some(event) = event else { return false };
        let id: u32 = msg_send![&event, eventID];
        let prop: Option<Retained<AnyObject>> = msg_send![&event, paramDescriptorForKeyword: code(b"prdt")];
        id == code(b"oapp") && prop.is_some_and(|p| { let v: u32 = msg_send![&p, enumCodeValue]; v == code(b"lgit") })
    }
}

// ---- notifications --------------------------------------------------------------------------
define_class!(
    #[unsafe(super(NSObject))]
    #[name = "CoraNotifications"]
    struct Notifications;
    unsafe impl NSObjectProtocol for Notifications {}
    unsafe impl UNUserNotificationCenterDelegate for Notifications {
        #[unsafe(method(userNotificationCenter:willPresentNotification:withCompletionHandler:))]
        fn will_present(&self, _c: &UNUserNotificationCenter, _n: &UNNotification, done: &block2::DynBlock<dyn Fn(UNNotificationPresentationOptions)>) {
            done.call((UNNotificationPresentationOptions::Banner | UNNotificationPresentationOptions::List,));
        }
        #[unsafe(method(userNotificationCenter:didReceiveNotificationResponse:withCompletionHandler:))]
        fn did_receive(&self, _c: &UNUserNotificationCenter, r: &UNNotificationResponse, done: &block2::DynBlock<dyn Fn()>) {
            let action = r.actionIdentifier().to_string();
            if action != "com.apple.UNNotificationDismissActionIdentifier" {
                let id = r.notification().request().identifier().to_string();
                tell(json!({ "type": "notification", "id": id, "action": action == "cora-action" }));
            }
            done.call(());
        }
    }
);

/// None when run outside an app bundle, where macOS has no notifications (and would throw).
fn center() -> Option<Retained<UNUserNotificationCenter>> {
    NSBundle::mainBundle().bundleIdentifier()?;
    Some(UNUserNotificationCenter::currentNotificationCenter())
}
pub fn start_notifications() {
    let Some(center) = center() else { return };
    let delegate: Retained<Notifications> = unsafe { msg_send![Notifications::class_ref(), new] };
    center.setDelegate(Some(objc2::runtime::ProtocolObject::from_ref(&*delegate)));
    std::mem::forget(delegate);   // the centre holds it weakly; it lives as long as the app
}
impl Notifications {
    fn class_ref() -> &'static AnyClass {
        <Self as objc2::ClassType>::class()
    }
}
pub fn notify(id: String, title: String, body: String, action: Option<String>) {
    let Some(c) = center() else { return };
    let send = RcBlock::new(move |ok: Bool, _e: *mut NSError| {
        if !ok.as_bool() {
            return;
        }
        let Some(c) = center() else { return };
        let content = UNMutableNotificationContent::new();
        content.setTitle(&NSString::from_str(&title));
        content.setBody(&NSString::from_str(&body));
        if let Some(text) = &action {
            let button = UNNotificationAction::actionWithIdentifier_title_options(ns_string!("cora-action"), &NSString::from_str(text), UNNotificationActionOptions::empty());
            let category = UNNotificationCategory::categoryWithIdentifier_actions_intentIdentifiers_options(
                ns_string!("cora-call"), &NSArray::from_retained_slice(&[button]), &NSArray::new(), UNNotificationCategoryOptions::empty());
            c.setNotificationCategories(&NSSet::from_retained_slice(&[category]));
            content.setCategoryIdentifier(ns_string!("cora-call"));
        }
        let request = UNNotificationRequest::requestWithIdentifier_content_trigger(&NSString::from_str(&id), &content, None);
        c.addNotificationRequest_withCompletionHandler(&request, None);
    });
    c.requestAuthorizationWithOptions_completionHandler(UNAuthorizationOptions::Alert, &send);
}

// ---- dialogs (all on the main thread) ---------------------------------------------------------
pub fn alert(title: &str, body: &str, buttons: &[&str], input: Option<&str>) -> (bool, String) {
    let mtm = MainThreadMarker::new().expect("main thread");
    let alert = NSAlert::new(mtm);
    alert.setMessageText(&NSString::from_str(title));
    alert.setInformativeText(&NSString::from_str(body));
    for b in buttons {
        alert.addButtonWithTitle(&NSString::from_str(b));
    }
    let field = input.map(|text| {
        let f = NSTextField::textFieldWithString(&NSString::from_str(text), mtm);
        f.setFrame(NSRect::new(NSPoint::new(0.0, 0.0), NSSize::new(260.0, 24.0)));
        alert.setAccessoryView(Some(&f));
        alert.window().setInitialFirstResponder(Some(&f));
        f
    });
    let ok = alert.runModal() == NSAlertFirstButtonReturn;
    (ok, field.map(|f| f.stringValue().to_string()).unwrap_or_default())
}
pub fn save_panel(title: &str, folder: &str, name: &str) -> Option<String> {
    let mtm = MainThreadMarker::new()?;
    let panel = NSSavePanel::savePanel(mtm);
    panel.setTitle(Some(&NSString::from_str(title)));
    panel.setNameFieldStringValue(&NSString::from_str(name));
    panel.setDirectoryURL(Some(&NSURL::fileURLWithPath(&NSString::from_str(folder))));
    panel.setCanCreateDirectories(true);
    NSApplication::sharedApplication(mtm).activate();
    if panel.runModal() != NSModalResponseOK {
        return None;
    }
    panel.URL()?.path().map(|p| p.to_string())
}

/// Hands a message to a page as data for one fixed function. As a new script each, WebKit kept
/// every one of them: some 4 KB per caption, all call long.
pub fn deliver(view: *mut std::ffi::c_void, channel: &str, args: &str) {
    let view = view as *mut AnyObject;
    let (channel, args) = (NSString::from_str(channel), NSString::from_str(args));
    let arguments = NSDictionary::from_slices(&[ns_string!("channel"), ns_string!("args")], &[&*channel, &*args]);
    unsafe {
        let world: Retained<AnyObject> = msg_send![class!(WKContentWorld), pageWorld];
        let _: () = msg_send![view, callAsyncJavaScript: ns_string!("window.__coraDeliver && __coraDeliver(channel, JSON.parse(args))"),
            arguments: &*arguments, inFrame: std::ptr::null::<AnyObject>(), inContentWorld: &*world,
            completionHandler: None::<&block2::DynBlock<dyn Fn(*mut AnyObject, *mut NSError)>>];
    }
}

// ---- page dialogs: Tauri's web view leaves alert(), confirm() and prompt() unanswered ----------
type Obj = *mut AnyObject;
fn message(s: Obj) -> String {
    unsafe { (s as *const NSString).as_ref() }.map(|s| s.to_string()).unwrap_or_default()
}
extern "C-unwind" fn page_alert(_: Obj, _: Sel, _: Obj, text: Obj, _: Obj, done: &block2::DynBlock<dyn Fn()>) {
    alert("Cora", &message(text), &["OK"], None);
    done.call(());
}
extern "C-unwind" fn page_confirm(_: Obj, _: Sel, _: Obj, text: Obj, _: Obj, done: &block2::DynBlock<dyn Fn(Bool)>) {
    done.call((Bool::new(alert("Cora", &message(text), &["OK", "Cancel"], None).0),));
}
extern "C-unwind" fn page_prompt(_: Obj, _: Sel, _: Obj, text: Obj, value: Obj, _: Obj, done: &block2::DynBlock<dyn Fn(*const NSString)>) {
    let (ok, answer) = alert(&message(text), "", &["OK", "Cancel"], Some(&message(value)));
    let answer = NSString::from_str(&answer);
    done.call((if ok { &*answer as *const NSString } else { std::ptr::null() },));
}
fn add_method(class: *const AnyClass, sel: Sel, imp: Imp, types: &std::ffi::CStr) {
    unsafe { objc2::ffi::class_addMethod(class as *mut AnyClass, sel, imp, types.as_ptr()) };
}
/// `view`: a WKWebView, on the main thread.
pub fn answer_page_dialogs(view: *mut std::ffi::c_void) {
    unsafe {
        let view = view as Obj;
        let delegate: Option<Retained<AnyObject>> = msg_send![view, UIDelegate];
        let Some(delegate) = delegate else { return };
        let class: *const AnyClass = delegate.class();
        add_method(class, sel!(webView:runJavaScriptAlertPanelWithMessage:initiatedByFrame:completionHandler:), std::mem::transmute::<extern "C-unwind" fn(_, _, _, _, _, &block2::DynBlock<dyn Fn()>), Imp>(page_alert), c"v@:@@@@?");
        add_method(class, sel!(webView:runJavaScriptConfirmPanelWithMessage:initiatedByFrame:completionHandler:), std::mem::transmute::<extern "C-unwind" fn(_, _, _, _, _, &block2::DynBlock<dyn Fn(Bool)>), Imp>(page_confirm), c"v@:@@@@?");
        add_method(class, sel!(webView:runJavaScriptTextInputPanelWithPrompt:defaultText:initiatedByFrame:completionHandler:), std::mem::transmute::<extern "C-unwind" fn(_, _, _, _, _, _, &block2::DynBlock<dyn Fn(*const NSString)>), Imp>(page_prompt), c"v@:@@@@@?");
        // WebKit notes what a delegate can do when it is set.
        let _: () = msg_send![view, setUIDelegate: std::ptr::null_mut::<AnyObject>()];
        let _: () = msg_send![view, setUIDelegate: &*delegate];
    }
}

// ---- the recording bar and call prompt ----------------------------------------------------------
define_class!(
    #[unsafe(super(NSPanel))]
    #[thread_kind = MainThreadOnly]
    #[name = "CoraPanel"]
    struct Panel;
    impl Panel {
        // Typing a note in the bar works without bringing Cora in front of the call.
        #[unsafe(method(canBecomeKeyWindow))]
        fn can_become_key(&self) -> bool { true }
        #[unsafe(method(canBecomeMainWindow))]
        fn can_become_main(&self) -> bool { false }
    }
);
#[link(name = "CoreGraphics", kind = "framework")]
unsafe extern "C" {
    fn CGEventCreate(source: *const std::ffi::c_void) -> *const std::ffi::c_void;
    fn CGEventGetLocation(event: *const std::ffi::c_void) -> NSPoint;
    fn CGGetActiveDisplayList(max: u32, list: *mut u32, count: *mut u32) -> i32;
    fn CGDisplayBounds(display: u32) -> NSRect;
}
#[link(name = "CoreFoundation", kind = "framework")]
unsafe extern "C" {
    static kCFRunLoopCommonModes: *const std::ffi::c_void;
    fn CFRelease(what: *const std::ffi::c_void);
    fn CFRunLoopGetMain() -> *const std::ffi::c_void;
    fn CFRunLoopWakeUp(run_loop: *const std::ffi::c_void);
    fn CFRunLoopPerformBlock(run_loop: *const std::ffi::c_void, mode: *const std::ffi::c_void, block: &block2::Block<dyn Fn()>);
}
/// The mouse, in points from the top left of the first display. Asked of the window server, so it
/// does not wait for the main thread, which may be inside a menu.
pub fn cursor() -> (f64, f64) {
    unsafe {
        let event = CGEventCreate(std::ptr::null());
        if event.is_null() { return (0.0, 0.0); }
        let at = CGEventGetLocation(event);
        CFRelease(event);
        (at.x, at.y)
    }
}
/// x, y, width and height of each display, the first one first.
pub fn displays() -> Vec<(f64, f64, f64, f64)> {
    let (mut ids, mut count) = ([0u32; 16], 0u32);
    unsafe { CGGetActiveDisplayList(16, ids.as_mut_ptr(), &mut count) };
    ids[..count.min(16) as usize].iter().map(|id| {
        let r = unsafe { CGDisplayBounds(*id) };
        (r.origin.x, r.origin.y, r.size.width, r.size.height)
    }).collect()
}
/// Runs `f` on the main thread, outside Tauri's own turn: Tauri handles nothing else during its turn,
/// and a menu opened in it would hold up everything until it closes.
pub fn later_on_main(f: impl FnOnce() + Send + 'static) {
    let f = std::cell::Cell::new(Some(f));
    let block = block2::RcBlock::new(move || if let Some(f) = f.take() { f() });
    unsafe {
        CFRunLoopPerformBlock(CFRunLoopGetMain(), kCFRunLoopCommonModes, &block);
        CFRunLoopWakeUp(CFRunLoopGetMain());
    }
}
/// Whatever happens while a panel closes, it must not stay on screen: a bar that is still there but dead
/// looks like a recording that cannot be stopped.
pub fn put_away(ns_window: *mut std::ffi::c_void) {
    let w = unsafe { &*(ns_window as *const NSWindow) };
    w.setIgnoresMouseEvents(true);
    w.setAlphaValue(0.0);
}
/// The next window Tauri makes is a panel: only a real NSPanel can stay out of the way of the app in
/// front. It gets its class the moment it is allocated. macOS looks an observer of a window up by the
/// class the window had when the observer was added, and it adds its own as soon as the window is set up:
/// a class changed later makes their removal throw, and the window never closes.
static NEXT_IS_PANEL: AtomicBool = AtomicBool::new(false);
static ALLOC: std::sync::OnceLock<Imp> = std::sync::OnceLock::new();
extern "C-unwind" fn alloc_window(class: *const AnyClass, sel: Sel, zone: *mut std::ffi::c_void) -> Obj {
    unsafe {
        let alloc = std::mem::transmute::<Imp, extern "C-unwind" fn(*const AnyClass, Sel, *mut std::ffi::c_void) -> Obj>(ALLOC.get().copied().unwrap());
        let window = alloc(class, sel, zone);
        // Tauri's own fields stay valid: they are in the memory just allocated for its class.
        if !window.is_null() && (*class).name() == c"TaoWindow" && NEXT_IS_PANEL.swap(false, Ordering::SeqCst) {
            objc2::ffi::object_setClass(window, <Panel as objc2::ClassType>::class());
        }
        window
    }
}
pub fn next_window_is_panel() {
    ALLOC.get_or_init(|| unsafe {
        let (meta, sel) = (objc2::ffi::object_getClass(class!(NSWindow) as *const AnyClass as *const AnyObject), sel!(allocWithZone:));
        let was = objc2::ffi::method_getImplementation(objc2::ffi::class_getInstanceMethod(meta, sel)).expect("every class can allocate");
        let new = std::mem::transmute::<extern "C-unwind" fn(*const AnyClass, Sel, *mut std::ffi::c_void) -> Obj, Imp>(alloc_window);
        objc2::ffi::class_replaceMethod(meta as *mut AnyClass, sel, new, c"@@:^v".as_ptr());
        was
    });
    NEXT_IS_PANEL.store(true, Ordering::SeqCst);
}
pub fn make_panel(ns_window: *mut std::ffi::c_void) {
    unsafe {
        if NEXT_IS_PANEL.swap(false, Ordering::SeqCst) {
            eprintln!("[Cora] the bar's window is not a panel");   // another Tauri: it would take the keyboard, but close
            return;
        }
        let w = &*(ns_window as *const NSPanel);
        w.setStyleMask(NSWindowStyleMask::Borderless | NSWindowStyleMask::NonactivatingPanel);
        w.setFloatingPanel(true);
        w.setLevel(NSScreenSaverWindowLevel + 1);
        w.setCollectionBehavior(NSWindowCollectionBehavior::CanJoinAllSpaces | NSWindowCollectionBehavior::FullScreenAuxiliary | NSWindowCollectionBehavior::Stationary | NSWindowCollectionBehavior::IgnoresCycle);
        w.setHidesOnDeactivate(false);
        w.setHasShadow(true);
    }
}
pub fn show_behind(ns_window: *mut std::ffi::c_void) {
    unsafe { &*(ns_window as *const NSWindow) }.orderFrontRegardless();
}
/// Sizes a window with its top-left corner staying where it is (macOS keeps the bottom one).
pub fn resize(ns_window: *mut std::ffi::c_void, width: f64, height: f64) {
    let w = unsafe { &*(ns_window as *const NSWindow) };
    let f = w.frame();
    w.setFrame_display(NSRect::new(NSPoint::new(f.origin.x, f.origin.y + f.size.height - height), NSSize::new(width, height)), true);
    w.invalidateShadow();
}

// ---- quitting -------------------------------------------------------------------------------------
static POWER_OFF: AtomicBool = AtomicBool::new(false);
extern "C-unwind" fn should_terminate(_: Obj, _: Sel, _: Obj) -> usize {
    if POWER_OFF.load(Ordering::SeqCst) {
        return 2; // later: main.js stops the recording, then exits
    }
    tell(json!({ "type": "quit" }));
    0 // ⌘Q and Dock > Quit: main.js decides (it hides Cora in the menu bar)
}
pub fn watch_system() {
    let mtm = MainThreadMarker::new().expect("main thread");
    let app = NSApplication::sharedApplication(mtm);
    if let Some(d) = app.delegate() {
        let d: &AnyObject = (*d).as_ref();
        add_method(d.class(), sel!(applicationShouldTerminate:), unsafe { std::mem::transmute::<extern "C-unwind" fn(_, _, _) -> usize, Imp>(should_terminate) }, c"Q@:@");
    }
    let center = NSWorkspace::sharedWorkspace().notificationCenter();
    let on = |name: &NSNotificationName, f: fn()| {
        let block = RcBlock::new(move |_n: std::ptr::NonNull<NSNotification>| f());
        let observer = unsafe { center.addObserverForName_object_queue_usingBlock(Some(name), None, None, &block) };
        std::mem::forget(observer);
    };
    unsafe {
        on(NSWorkspaceWillPowerOffNotification, || {
            POWER_OFF.store(true, Ordering::SeqCst);
            crate::ui::shut_down();
        });
        on(NSWorkspaceDidWakeNotification, || tell(json!({ "type": "resume" })));
    }
}

// ---- figures ------------------------------------------------------------------------------------------
pub fn sysctl_string(name: &std::ffi::CStr) -> String {
    let mut buf = [0u8; 64];
    let mut len = buf.len();
    unsafe { libc::sysctlbyname(name.as_ptr(), buf.as_mut_ptr().cast(), &mut len, std::ptr::null_mut(), 0) };
    String::from_utf8_lossy(&buf[..len]).trim_end_matches('\0').to_string()
}
pub fn translated() -> bool {
    let (mut v, mut len) = (0i32, 4usize);
    unsafe { libc::sysctlbyname(c"sysctl.proc_translated".as_ptr(), (&mut v as *mut i32).cast(), &mut len, std::ptr::null_mut(), 0) };
    v == 1
}
/// CPU since the last call and memory of Cora itself and of the WebKit processes that draw its pages.
pub fn metrics() -> Value {
    use std::collections::HashMap;
    static LAST: std::sync::Mutex<Option<(std::time::Instant, HashMap<i32, u64>)>> = std::sync::Mutex::new(None);
    let owner: Option<unsafe extern "C" fn(i32) -> i32> = unsafe {
        let f = libc::dlsym(libc::RTLD_DEFAULT, c"responsibility_get_pid_responsible_for_pid".as_ptr());
        (!f.is_null()).then(|| std::mem::transmute::<*mut libc::c_void, unsafe extern "C" fn(i32) -> i32>(f))
    };
    let me = std::process::id() as i32;
    let group = owner.map(|f| unsafe { f(me) });   // Cora itself, or the terminal it was started from
    let mut pids = vec![0i32; 8192];
    let n = unsafe { libc::proc_listallpids(pids.as_mut_ptr().cast(), (pids.len() * 4) as i32) }.max(0) as usize;
    let mut last = LAST.lock().unwrap();
    let now = std::time::Instant::now();
    let mut used = HashMap::new();
    let mut out = Vec::new();
    for &pid in &pids[..n.min(pids.len())] {
        if pid != me {
            let Some(owner) = owner else { continue };
            let mut name = [0u8; 256];
            let len = unsafe { libc::proc_name(pid, name.as_mut_ptr().cast(), 256) }.max(0) as usize;
            if !name[..len].starts_with(b"com.apple.WebKit") || Some(unsafe { owner(pid) }) != group {
                continue;
            }
        }
        let mut info: libc::proc_taskinfo = unsafe { std::mem::zeroed() };
        let size = std::mem::size_of::<libc::proc_taskinfo>() as i32;
        if unsafe { libc::proc_pidinfo(pid, libc::PROC_PIDTASKINFO, 0, (&mut info as *mut libc::proc_taskinfo).cast(), size) } != size {
            continue;
        }
        let total = info.pti_total_user + info.pti_total_system;
        let cpu = last.as_ref().and_then(|(at, m)| m.get(&pid).map(|p| ticks_to_ns(total.saturating_sub(*p)) / (now - *at).as_nanos().max(1) as f64 * 100.0)).unwrap_or(0.0);
        used.insert(pid, total);
        out.push(json!({ "pid": pid, "cpu": cpu, "rssKb": info.pti_resident_size / 1024 }));
    }
    *last = Some((now, used));
    json!(out)
}
fn ticks_to_ns(ticks: u64) -> f64 {
    #[repr(C)]
    struct Base { numer: u32, denom: u32 }
    extern "C" { fn mach_timebase_info(info: *mut Base) -> i32; }
    let mut b = Base { numer: 1, denom: 1 };
    unsafe { mach_timebase_info(&mut b) };
    ticks as f64 * b.numer as f64 / b.denom.max(1) as f64
}

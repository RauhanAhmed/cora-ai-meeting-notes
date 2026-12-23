// Recording bar as a non-activating, always-on-top panel over full-screen apps.
// Tauri's window flags cover focusable/transparent/always-on-top/all-spaces;
// the level and collection behaviour for full-screen auxiliary are set on the NSWindow.
use std::ffi::c_void;

#[cfg(target_os = "macos")]
pub fn configure_panel(ns_window: *mut c_void) {
    use objc2_app_kit::{NSWindow, NSWindowCollectionBehavior, NSWindowStyleMask};
    // Electron uses 'screen-saver' level 1 (setAlwaysOnTop(true, 'screen-saver', 1)).
    const NS_SCREEN_SAVER_WINDOW_LEVEL: isize = 1000;
    unsafe {
        let window: &NSWindow = &*(ns_window as *const NSWindow);
        window.setLevel(NS_SCREEN_SAVER_WINDOW_LEVEL);
        window.setCollectionBehavior(
            NSWindowCollectionBehavior::CanJoinAllSpaces
                | NSWindowCollectionBehavior::FullScreenAuxiliary
                | NSWindowCollectionBehavior::Stationary
                | NSWindowCollectionBehavior::IgnoresCycle,
        );
        window.setStyleMask(window.styleMask() | NSWindowStyleMask::NonactivatingPanel);
        window.setHidesOnDeactivate(false);
    }
}

#[cfg(not(target_os = "macos"))]
pub fn configure_panel(_ns_window: *mut c_void) {}

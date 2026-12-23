fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "get_recording_state",
                "start_recording",
                "stop_recording",
                "get_permission_status",
                "probe_report",
            ]),
        ),
    )
    .expect("tauri build script failed");
}

fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&["cora_invoke", "cora_drag"]),
        ),
    )
    .expect("tauri build script failed");
}

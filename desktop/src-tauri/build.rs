fn main() {
    // Listing the commands makes them require a permission, which only the local setup window gets.
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["get_server", "test_server", "connect", "forget_server"])),
    )
    .expect("failed to run the Tauri build script");
}

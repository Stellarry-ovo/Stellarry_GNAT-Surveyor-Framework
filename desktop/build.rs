fn main() {
    println!("cargo:rerun-if-env-changed=STELLARRY_EMBED_SERVICE");
    println!("cargo:rustc-check-cfg=cfg(embedded_service)");
    if let Ok(path) = std::env::var("STELLARRY_EMBED_SERVICE") {
        let path = std::fs::canonicalize(path).expect("embedded service not found");
        println!("cargo:rerun-if-changed={}", path.display());
        println!("cargo:rustc-cfg=embedded_service");
        println!("cargo:rustc-env=STELLARRY_EMBED_SERVICE={}", path.display());
    }
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["desktop_action", "desktop_smoke_report", "save_export"])
    )).expect("failed to build desktop permissions")
}

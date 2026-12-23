from pathlib import Path
import json
import tomllib


def test_context_menu_does_not_depend_on_native_ipc():
    root = Path(__file__).resolve().parents[1]
    bridge = (root / "web" / "_tauri_bridge.js").read_text(encoding="utf-8")
    assert 'if (!window.__TAURI__?.core?.invoke) return' not in bridge
    assert 'const bridge = window.stellarryDesktop || {' in bridge
    assert 'navigator.clipboard.readText()' in bridge
    assert 'document.addEventListener("contextmenu"' in bridge
    css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    assert '.desktop-context-menu { position:fixed; z-index:10000;' in css
    assert '.desktop-context-menu button:hover' in css


def test_protected_build_embeds_service_in_single_public_executable():
    root = Path(__file__).resolve().parents[1]
    native = (root / "desktop" / "src" / "main.rs").read_text(encoding="utf-8")
    build = (root / "tools" / "build_tauri_protected.ps1").read_text(encoding="utf-8-sig")
    assert 'include_bytes!(env!("STELLARRY_EMBED_SERVICE"))' in native
    assert 'Join-Path $output \'Stellarry_GNAT.exe\'' in build
    assert "Compress-Archive -Path (Join-Path $packageRoot '*')" in build
    assert "(Join-Path $frameworkScoring 'V2.0.json')" in build
    protection = (root / "tools" / "advanced_protection.py").read_text(encoding="utf-8")
    assert 'RELEASED_SCORING_FILES = frozenset({"V2.0.json"})' in protection


def test_executable_metadata_identifies_individual_author_not_company():
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "desktop" / "tauri.conf.json").read_text(encoding="utf-8"))
    cargo = tomllib.loads((root / "desktop" / "Cargo.toml").read_text(encoding="utf-8"))
    assert config["bundle"]["publisher"] == ""
    assert "星空（个人作者）" in config["bundle"]["copyright"]
    assert cargo["package"]["authors"] == ["星空"]

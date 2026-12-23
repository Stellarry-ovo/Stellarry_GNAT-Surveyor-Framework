from Stellarry_GNAT._runtime.protection_runtime import prepare_payload

prepare_payload()

from Stellarry_GNAT.web.tauri_service import serve_desktop_service

if __name__ == "__main__":
    serve_desktop_service()

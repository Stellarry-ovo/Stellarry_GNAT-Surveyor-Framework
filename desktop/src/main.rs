#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    collections::HashSet,
    fs::{self, File},
    io::{Read, Write},
    net::TcpStream,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{atomic::{AtomicBool, Ordering}, Mutex},
    thread,
    time::{Duration, Instant},
    hash::{Hash, Hasher},
};
use std::os::windows::process::CommandExt;
use serde::Deserialize;
use tauri::{Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

#[derive(Clone, Deserialize)]
struct ServiceSession { url: String, control_url: String, token: String, #[serde(default)] theme: String }

struct DesktopState {
    root: PathBuf,
    session: ServiceSession,
    child: Mutex<Child>,
    exiting: AtomicBool,
    english: AtomicBool,
    shutdown_pending: Mutex<HashSet<String>>,
}

fn project_root() -> Result<PathBuf, String> {
    if let Some(path) = std::env::var_os("STELLARRY_PROJECT_DIR") {
        let root = PathBuf::from(path);
        if root.join("Stellarry_GNAT/desktop/web_ui.py").is_file() || root.join("Stellarry_GNAT.runtime.exe").is_file() { return Ok(root); }
    }
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    #[cfg(embedded_service)]
    return exe.parent().map(PathBuf::from).ok_or_else(|| "无法确定程序目录".into());
    #[cfg(not(embedded_service))]
    {
    for root in exe.ancestors().skip(1) {
        if root.join("Stellarry_GNAT/desktop/web_ui.py").is_file() || root.join("Stellarry_GNAT.runtime.exe").is_file() { return Ok(root.to_path_buf()); }
    }
    Err("找不到勘测器项目文件，请保持完整的程序目录结构".into())
    }
}

fn service_executable(root: &PathBuf) -> Result<PathBuf, String> {
    #[cfg(embedded_service)]
    {
        let payload = include_bytes!(env!("STELLARRY_EMBED_SERVICE"));
        let mut hash = std::collections::hash_map::DefaultHasher::new();
        payload.hash(&mut hash);
        let directory = std::env::temp_dir().join("StellarryGNATSurveyorService")
            .join(format!("{:016x}", hash.finish()));
        fs::create_dir_all(&directory).map_err(|e| e.to_string())?;
        let executable = directory.join("Stellarry_GNAT.service.exe");
        if fs::read(&executable).ok().as_deref() != Some(payload.as_slice()) {
            let temporary = directory.join(format!("service_{}.tmp", std::process::id()));
            fs::write(&temporary, payload).map_err(|e| e.to_string())?;
            fs::rename(&temporary, &executable).map_err(|e| e.to_string())?;
        }
        let _ = root;
        Ok(executable)
    }
    #[cfg(not(embedded_service))]
    Ok(root.join("Stellarry_GNAT.runtime.exe"))
}

fn start_service(root: &PathBuf) -> Result<(Child, ServiceSession), String> {
    let data = std::env::var_os("NMS_SCORE_FINDER_DATA_DIR")
        .map(PathBuf::from).unwrap_or_else(|| root.join("user_data"));
    fs::create_dir_all(&data).map_err(|e| e.to_string())?;
    let readiness = data.join(format!(".desktop_session_{}.json", std::process::id()));
    let _ = fs::remove_file(&readiness);
    let log = File::create(data.join("desktop_service_error.log")).map_err(|e| e.to_string())?;
    let python = std::env::var_os("STELLARRY_SURVEYOR_PYTHON");
    #[cfg(not(embedded_service))]
    let python = python.or_else(|| root.join("Stellarry_GNAT/web/tauri_service.py").is_file()
        .then(|| std::ffi::OsString::from("python.exe")));
    let mut command = if let Some(python) = python {
        let mut cmd = Command::new(python);
        cmd.args(["-B", "-c", "from Stellarry_GNAT.web.tauri_service import serve_desktop_service; serve_desktop_service()"]);
        cmd
    } else {
        Command::new(service_executable(root)?)
    };
    let mut child = command
        .current_dir(root)
        .env("STELLARRY_PROJECT_DIR", root)
        .env("NMS_SCORE_FINDER_DATA_DIR", &data)
        .env("STELLARRY_DESKTOP_READY_FILE", &readiness)
        .env("STELLARRY_DESKTOP_PARENT_PID", std::process::id().to_string())
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("STELLARRY_GNAT_DISABLE_AUTOSTART", "1")
        .creation_flags(0x08000000)
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::from(log))
        .spawn().map_err(|e| format!("无法启动后台服务：{e}"))?;
    let deadline = Instant::now() + Duration::from_secs(90);
    loop {
        if let Ok(text) = fs::read_to_string(&readiness) {
            let parsed: ServiceSession = serde_json::from_str(&text).map_err(|e| e.to_string())?;
            let _ = fs::remove_file(&readiness);
            return Ok((child, parsed));
        }
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            return Err(format!("后台服务启动失败（{status}），请查看 {}", data.join("desktop_service_error.log").display()));
        }
        if Instant::now() > deadline {
            let _ = child.kill();
            let _ = child.wait();
            return Err("后台服务启动超时，请查看 user_data/desktop_service_error.log".into());
        }
        thread::sleep(Duration::from_millis(80));
    }
}

fn shutdown_service(state: &DesktopState) {
    // Retry the authenticated stop request if a transient socket failure occurs.
    // Never kill a service that may still be committing accepted database rows.
    loop {
      if state.child.lock().unwrap().try_wait().ok().flatten().is_some() { break; }
      if let Ok(url) = tauri::Url::parse(&state.session.control_url) {
        if let Ok(mut stream) = TcpStream::connect_timeout(
            &std::net::SocketAddr::from(([127, 0, 0, 1], url.port().unwrap_or(80))), Duration::from_secs(2)) {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
            let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
            let body = "{}";
            let request = format!("POST /api/desktop/shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nX-App-Token: {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}", state.session.token, body.len(), body);
            let _ = stream.write_all(request.as_bytes());
            let _ = stream.read(&mut [0; 256]);
        }
      }
      thread::sleep(Duration::from_millis(500));
    }
}

fn request_quit(app: tauri::AppHandle) {
    if app.state::<DesktopState>().exiting.swap(true, Ordering::SeqCst) { return; }
    let windows = app.webview_windows();
    *app.state::<DesktopState>().shutdown_pending.lock().unwrap() = windows.keys().cloned().collect();
    for window in windows.values() {
        let _ = window.eval("window.prepareDesktopShutdown?.()");
    }
    thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_secs(3);
        while !app.state::<DesktopState>().shutdown_pending.lock().unwrap().is_empty() {
            if Instant::now() >= deadline {
                // An unresponsive page must not keep requesting a stopped service.
                let pending = app.state::<DesktopState>().shutdown_pending.lock().unwrap().clone();
                for label in pending {
                    if let Some(window) = app.get_webview_window(&label) { let _ = window.destroy(); }
                }
                break;
            }
            thread::sleep(Duration::from_millis(20));
        }
        shutdown_service(&app.state::<DesktopState>());
        app.exit(0);
    });
}

fn restore_main(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show(); let _ = window.unminimize(); let _ = window.set_focus();
    }
}

fn open_panel(app: &tauri::AppHandle, kind: &str) -> Result<(), String> {
    if !matches!(kind, "detail" | "results") { return Err("不支持的独立窗口".into()); }
    if let Some(window) = app.get_webview_window(kind) {
        if std::env::var_os("STELLARRY_TAURI_QA_HIDDEN").is_none() {
            window.show().map_err(|e| e.to_string())?;
            window.unminimize().map_err(|e| e.to_string())?;
            window.set_focus().map_err(|e| e.to_string())?;
        }
        return Ok(());
    }
    let mut url = tauri::Url::parse(&app.state::<DesktopState>().session.url).map_err(|e| e.to_string())?;
    url.query_pairs_mut().append_pair("panel", kind);
    WebviewWindowBuilder::new(app, kind, WebviewUrl::External(url))
        .title(if kind == "detail" { "Stellarry_GNAT · 星球详细信息" } else { "Stellarry_GNAT · 已收录星球" })
        .inner_size(980.0, 720.0).min_inner_size(720.0, 480.0)
        // Independent top-level windows: no parent/owner and no tool-window flags.
        .transparent(true).decorations(false).resizable(true).center()
        .always_on_top(false).skip_taskbar(false)
        .visible(std::env::var_os("STELLARRY_TAURI_QA_HIDDEN").is_none())
        .build().map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
async fn desktop_action(window: WebviewWindow, app: tauri::AppHandle,
                        action: String, value: Option<String>) -> Result<String, String> {
    let value = value.unwrap_or_default();
    match action.as_str() {
        "setLanguage" => {
            let english = value == "en";
            app.state::<DesktopState>().english.store(english, Ordering::SeqCst);
            for (label, view) in app.webview_windows() {
                let title = match (english, label.as_str()) {
                    (true, "detail") => "Stellarry_GNAT · Planet details",
                    (true, "results") => "Stellarry_GNAT · Archived planets",
                    (true, _) => "Stellarry_GNAT Planet Surveyor",
                    (false, "detail") => "Stellarry_GNAT · 星球详细信息",
                    (false, "results") => "Stellarry_GNAT · 已收录星球",
                    _ => "Stellarry_GNAT 星球勘测器",
                };
                view.set_title(title).map_err(|e| e.to_string())?;
            }
            if let Some(tray) = app.tray_by_id("surveyor") {
                let show = tauri::menu::MenuItem::with_id(&app, "show", if english {"Show main window"} else {"显示主窗口"}, true, None::<&str>).map_err(|e| e.to_string())?;
                let exit = tauri::menu::MenuItem::with_id(&app, "exit", if english {"Quit"} else {"退出"}, true, None::<&str>).map_err(|e| e.to_string())?;
                let menu = tauri::menu::Menu::with_items(&app, &[&show, &exit]).map_err(|e| e.to_string())?;
                tray.set_menu(Some(menu)).map_err(|e| e.to_string())?;
                tray.set_tooltip(Some(if english {"Stellarry_GNAT Planet Surveyor"} else {"Stellarry_GNAT 星球勘测器"})).map_err(|e| e.to_string())?;
            }
        }
        "shutdownReady" => { app.state::<DesktopState>().shutdown_pending.lock().unwrap().remove(window.label()); }
        "windowState" => return Ok(serde_json::json!({
            "label": window.label(), "alwaysOnTop": window.is_always_on_top().map_err(|e| e.to_string())?,
            "hwnd": window.hwnd().map_err(|e| e.to_string())?.0 as usize,
        }).to_string()),
        "toggleAlwaysOnTop" => {
            let pinned = window.is_always_on_top().map_err(|e| e.to_string())?;
            window.set_always_on_top(!pinned).map_err(|e| e.to_string())?;
            return Ok(window.is_always_on_top().map_err(|e| e.to_string())?.to_string());
        }
        "startMove" => window.start_dragging().map_err(|e| e.to_string())?,
        "minimize" => window.minimize().map_err(|e| e.to_string())?,
        "toggleMaximize" => {
            if window.is_maximized().map_err(|e| e.to_string())? {
                window.unmaximize().map_err(|e| e.to_string())?;
            } else { window.maximize().map_err(|e| e.to_string())?; }
        }
        "closeWindow" => {
            if window.label() == "main" {
                window.eval("window.requestMainWindowClose?.()").map_err(|e| e.to_string())?;
            } else { window.destroy().map_err(|e| e.to_string())?; }
        }
        "minimizeToTray" => window.hide().map_err(|e| e.to_string())?,
        "restoreFromTray" => restore_main(&app),
        "quitApplication" => request_quit(app),
        "openPanel" => open_panel(&app, &value)?,
        "setTitlebarTheme" => {
            window.set_theme(Some(if matches!(value.as_str(),"dark"|"transparent") { tauri::Theme::Dark } else { tauri::Theme::Light }))
                .map_err(|e| e.to_string())?;
        }
        "clipboardRead" => return arboard::Clipboard::new().and_then(|mut c| c.get_text()).map_err(|e| e.to_string()),
        "clipboardWrite" => arboard::Clipboard::new().and_then(|mut c| c.set_text(value)).map_err(|e| e.to_string())?,
        "chooseLegacyDirectory" | "chooseBackground" | "chooseDatabase" | "chooseSaveDirectory" | "chooseGameExecutable" | "chooseFrameworkTemplate" => {
            let root = app.state::<DesktopState>().root.clone();
            let english = app.state::<DesktopState>().english.load(Ordering::SeqCst);
            let mut dialog = rfd::AsyncFileDialog::new();
            if !value.is_empty() && action != "chooseFrameworkTemplate" { dialog = dialog.set_directory(&value); }
            let selected = match action.as_str() {
                "chooseLegacyDirectory" => dialog.set_title(if english {"Choose previous Surveyor folder"} else {"选择旧勘测器文件夹"}).pick_folder().await,
                "chooseBackground" => dialog.set_title(if english {"Choose background image or video"} else {"选择背景图片或视频"})
                    .add_filter(if english {"Images or videos"} else {"图片或视频"}, &["jpg","jpeg","png","webp","gif","mp4","webm"]).pick_file().await,
                "chooseDatabase" => dialog.set_title(if english {"Import survey database"} else {"导入勘测器数据库"}).add_filter("SQLite", &["sqlite3","sqlite","db"]).pick_file().await,
                "chooseSaveDirectory" => dialog.set_title(if english {"Select No Man's Sky Steam save folder"} else {"选择无人深空 Steam 存档目录"}).pick_folder().await,
                "chooseGameExecutable" => dialog.set_title(if english {"Select No Man's Sky NMS.exe"} else {"选择无人深空 NMS.exe"}).add_filter("No Man's Sky", &["exe"]).pick_file().await,
                _ => dialog.set_title(match (english, value.as_str()) { (true, "secondary") => "Import secondary filter", (true, "filter") => "Import filter", (true, _) => "Import scoring profile", (false, "secondary") => "导入二次筛选器模板", (false, "filter") => "导入筛选器模板", _ => "导入评分版本模板" })
                    .set_directory(root.join("framework")).add_filter(if english {"Scoring and filter templates"} else {"评分与筛选模板"}, &["json", "txt"]).pick_file().await,
            };
            return Ok(selected.map(|file| file.path().to_string_lossy().into_owned()).unwrap_or_default());
        }
        _ => return Err("未知桌面操作".into()),
    }
    Ok(String::new())
}

#[tauri::command]
async fn save_export(name: String, data: Vec<u8>) -> Result<String, String> {
    let extension = if name.ends_with(".png") { "png" }
        else if name.ends_with(".xlsx") { "xlsx" } else { return Err("不支持的导出类型".into()); };
    if name.contains('/') || name.contains('\\') || data.is_empty() {
        return Err("导出内容无效".into());
    }
    let selected = rfd::AsyncFileDialog::new()
        .set_title("保存导出文件")
        .set_file_name(&name)
        .add_filter(if extension == "png" { "PNG 图片" } else { "Excel 表格" }, &[extension])
        .save_file().await;
    if let Some(file) = selected {
        fs::write(file.path(), data).map_err(|e| e.to_string())?;
        Ok(file.path().to_string_lossy().into_owned())
    } else { Ok(String::new()) }
}

#[tauri::command]
fn desktop_smoke_report(app: tauri::AppHandle, report: serde_json::Value) {
    if let Some(path) = std::env::var_os("STELLARRY_TAURI_SMOKE_REPORT") {
        let _ = fs::write(PathBuf::from(path), serde_json::to_vec_pretty(&report).unwrap());
        request_quit(app);
    }
}

fn main() {
    let mut context = tauri::generate_context!();
    let scope = std::env::var_os("NMS_SCORE_FINDER_DATA_DIR").map(PathBuf::from)
        .or_else(|| project_root().ok().map(|root| root.join("user_data")));
    let mut hash = std::collections::hash_map::DefaultHasher::new();
    scope.hash(&mut hash);
    context.config_mut().identifier = format!("com.stellarry.gnat.surveyor.d{:x}", hash.finish());
    let result = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| restore_main(app)))
        .invoke_handler(tauri::generate_handler![desktop_action, desktop_smoke_report, save_export])
        .setup(|app| {
            let root = project_root().map_err(std::io::Error::other)?;
            let (child, session) = start_service(&root).map_err(std::io::Error::other)?;
            let initial_theme = if session.theme == "dark" { tauri::Theme::Dark } else { tauri::Theme::Light };
            let mut url = tauri::Url::parse(&session.url)?;
            if std::env::var_os("STELLARRY_TAURI_SMOKE_REPORT").is_some() {
                url.query_pairs_mut().append_pair("desktop-smoke", "1");
            }
            app.manage(DesktopState { root, session, child: Mutex::new(child), exiting: AtomicBool::new(false), english: AtomicBool::new(false), shutdown_pending: Mutex::new(HashSet::new()) });
            let monitor_app = app.handle().clone();
            thread::spawn(move || loop {
                thread::sleep(Duration::from_millis(500));
                let state = monitor_app.state::<DesktopState>();
                if state.exiting.load(Ordering::SeqCst) { break; }
                if state.child.lock().unwrap().try_wait().ok().flatten().is_some() {
                    state.exiting.store(true, Ordering::SeqCst);
                    monitor_app.exit(0);
                    break;
                }
            });
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
                .title("Stellarry_GNAT 星球勘测器")
                .theme(Some(initial_theme))
                .inner_size(1000.0, 660.0).min_inner_size(960.0, 620.0)
                .transparent(true).decorations(false).resizable(true).center()
                .visible(std::env::var_os("STELLARRY_TAURI_QA_HIDDEN").is_none()).build()?;
            window.set_icon(app.default_window_icon().unwrap().clone())?;
            let show = tauri::menu::MenuItem::with_id(app, "show", "显示主窗口", true, None::<&str>)?;
            let exit = tauri::menu::MenuItem::with_id(app, "exit", "退出", true, None::<&str>)?;
            let menu = tauri::menu::Menu::with_items(app, &[&show, &exit])?;
            tauri::tray::TrayIconBuilder::with_id("surveyor").icon(app.default_window_icon().unwrap().clone())
                .tooltip("Stellarry_GNAT 星球勘测器").menu(&menu).show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() { "show" => restore_main(app), "exit" => request_quit(app.clone()), _ => {} })
                .on_tray_icon_event(|tray, event| {
                    if matches!(event, tauri::tray::TrayIconEvent::Click { button: tauri::tray::MouseButton::Left, button_state: tauri::tray::MouseButtonState::Up, .. }) {
                        restore_main(tray.app_handle());
                    }
                }).build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" && !window.state::<DesktopState>().exiting.load(Ordering::SeqCst) {
                    api.prevent_close();
                    if let Some(webview) = window.app_handle().get_webview_window("main") {
                        let _ = webview.eval("window.requestMainWindowClose?.()");
                    }
                }
            }
        })
        .build(context);
    match result {
        Ok(app) => app.run(|handle, event| {
            if let tauri::RunEvent::ExitRequested { api, .. } = event {
                if !handle.state::<DesktopState>().exiting.load(Ordering::SeqCst) {
                    api.prevent_exit(); request_quit(handle.clone());
                }
            }
        }),
        Err(error) => {
            if std::env::var_os("STELLARRY_TAURI_QA_HIDDEN").is_some() {
                eprintln!("desktop startup failed: {error}");
                std::process::exit(1);
            }
            rfd::MessageDialog::new().set_title("Stellarry_GNAT")
                .set_description(format!("桌面程序启动失败：{error}"))
                .set_level(rfd::MessageLevel::Error).show();
            std::process::exit(1);
        }
    }
}

"""Exercise the real Tauri page and native IPC with isolated application data."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

from tools.browser_frontend_driver import DevToolsPage, _free_port

ROOT = Path(__file__).resolve().parents[1]


def save_test_export(page, pid, selector, destination):
    """Exercise the same Windows save dialog as the user, within this QA process."""
    import win32gui
    import win32process
    import win32con
    if destination.exists() or not destination.resolve().is_relative_to((ROOT / ".build").resolve()):
        raise ValueError("Export tests need a fresh path under .build")
    page.evaluate(f"document.querySelector('{selector}').click()")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        dialogs = []
        def collect(hwnd, _):
            if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                    and win32gui.GetClassName(hwnd) == "#32770"
                    and win32gui.GetWindowText(hwnd) == "保存导出文件"):
                dialogs.append(hwnd)
        win32gui.EnumWindows(collect, None)
        if len(dialogs) == 1:
            dialog = dialogs[0]
            edits = []
            def collect_filename(hwnd, _):
                if win32gui.GetClassName(hwnd) == "Edit" and win32gui.IsWindowVisible(hwnd):
                    edits.append(hwnd)
            win32gui.EnumChildWindows(dialog, collect_filename, None)
            if len(edits) == 1:
                win32gui.SendMessage(edits[0], win32con.WM_SETTEXT, 0, str(destination))
                win32gui.PostMessage(dialog, win32con.WM_COMMAND, win32con.IDOK, 0)
                page.wait_for(f"!document.querySelector('{selector}').disabled")
                if destination.is_file():
                    return
                break
        time.sleep(.1)
    raise AssertionError((selector, page.evaluate("document.querySelector('#toast')?.textContent")))


def wait_async(page, expression, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if page.evaluate(expression, await_promise=True):
            return
        time.sleep(0.2)
    raise TimeoutError(expression)


def connect_target(port: int, label: str) -> DevToolsPage:
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as response:
            targets = json.load(response)
        target = next((x for x in targets if x.get("type") == "page" and
                       (f"panel={label}" in x.get("url", "") if label != "main"
                        else "panel=" not in x.get("url", ""))), None)
        if target:
            import websocket
            page = DevToolsPage(port)
            page._socket = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
            page.wait_for("window.surveyorInitialised === true")
            return page
        time.sleep(.1)
    raise TimeoutError(f"Missing {label} window")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--preview-record", help="Select this archived portal after stopping the live survey")
    parser.add_argument("--measure-speed", action="store_true", help="Measure uninterrupted live surveying")
    parser.add_argument("--foreground-game", action="store_true", help="Tray the surveyor and request game focus once during measurement")
    parser.add_argument("--manual-refresh", action="store_true")
    parser.add_argument("--threaded", action="store_true")
    parser.add_argument("--speed-seconds", type=int, choices=range(10, 3601, 10),
                        metavar="SECONDS", default=120, help="Multiple of 10 seconds, up to 3600")
    parser.add_argument("--calibration-only", action="store_true")
    parser.add_argument("--use-verified-session", type=Path,
                        help="Reuse a previous live test's verified calibration file for the same game")
    parser.add_argument("--secondary", action="store_true")
    parser.add_argument("--jump", action="store_true")
    parser.add_argument("--save-slot", type=int, choices=range(1, 16),
                        help="Explicitly confirmed currently loaded save slot for a live jump")
    parser.add_argument("--jump-portal", default="2108FE3B35A2", choices=("2108FE3B35A2", "1092FC199985"))
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--delete", action="store_true")
    parser.add_argument("--game-pid", type=int,
                        help="Select this already-running NMS.exe PID in the UI before live calibration")
    parser.add_argument("--package", type=Path)
    parser.add_argument("--save-exports", action="store_true")
    parser.add_argument("--data-directory", type=Path)
    parser.add_argument("--report-directory", type=Path,
                        help="Write this run's report and screenshots to an isolated directory")
    args = parser.parse_args()
    if args.foreground_game and not (args.live and args.measure_speed and args.game_pid):
        parser.error("--foreground-game needs --live --measure-speed and --game-pid")
    report_root = args.report_directory.resolve() if args.report_directory else ROOT / "outputs" / "tauri_migration"
    output = report_root / ("deletion.json" if args.delete else "upload.json" if args.upload else "package_smoke.json" if args.package else "secondary_ui.json" if args.secondary else "live.json" if args.live else "jump.json" if args.jump else "desktop.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    data = output.parent / ("deletion_test_user_data" if args.delete else "package_test_user_data" if args.package else "live_user_data" if args.live or args.secondary else "test_user_data")
    if args.secondary and not args.data_directory:
        data = output.parent / f"secondary_test_user_data_{time.time_ns()}"
    if args.data_directory:
        data = args.data_directory.resolve()
    data.mkdir(parents=True, exist_ok=True)
    if args.use_verified_session:
        import shutil
        if not args.game_pid or not (args.live or args.jump or args.upload) or args.calibration_only:
            parser.error("A verified session needs an explicit game PID and a live operation")
        destination = data / "runtime_compatibility.json"
        if destination.exists():
            parser.error("Use a fresh test directory")
        shutil.copyfile(args.use_verified_session / "runtime_compatibility.json", destination)
    port = _free_port()
    app_root = args.package.resolve() if args.package else ROOT
    if args.secondary and not args.package:
        import shutil
        app_root = output.parent / f"secondary_test_application_{time.time_ns()}"
        (app_root / "framework").mkdir(parents=True)
        shutil.copytree(ROOT / "framework" / "game_runtime", app_root / "framework" / "game_runtime")
        for kind in ("scoring", "filters"):
            shutil.copytree(ROOT / "framework" / kind, app_root / "framework" / kind)
        # Tauri accepts STELLARRY_PROJECT_DIR only for a recognizable project
        # root. Keep this marker in the disposable fixture so the service never
        # falls back to the real project's templates during isolation tests.
        (app_root / "Stellarry_GNAT/desktop").mkdir(parents=True)
        (app_root / "Stellarry_GNAT/desktop/web_ui.py").write_text("# isolated Tauri QA project marker\n", encoding="utf-8")
    env = dict(os.environ, STELLARRY_PROJECT_DIR=str(app_root), STELLARRY_SURVEYOR_PYTHON=sys.executable,
               NMS_SCORE_FINDER_DATA_DIR=str(data), STELLARRY_TAURI_QA_HIDDEN="1",
               STELLARRY_SURVEYOR_DATABASE=str(data / "legacy_survey.db"),
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}")
    if args.secondary and not args.package:
        source_path = str(ROOT)
        existing_python_path = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            path for path in (source_path, existing_python_path) if path
        )
    if args.package or (args.save_exports and not args.secondary):
        env.pop("STELLARRY_SURVEYOR_PYTHON", None)
    executable_root = args.package.resolve() if args.package else ROOT
    executable = executable_root / "Stellarry_GNAT.exe"
    process = subprocess.Popen([str(executable)], cwd=executable_root, env=env,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    pages = []
    report = {"host": "tauri", "checks": {}}
    check = report["checks"]
    try:
        page = DevToolsPage(port)
        page.connect(timeout=90)
        pages.append(page)
        page.wait_for("typeof api === 'function' && !!window.stellarryDesktop")
        page.evaluate("Object.defineProperty(AbortSignal,'any',{value:undefined,configurable:true})")
        page.evaluate("document.querySelector('#agreementText').value=document.querySelector('.agreement-label strong').textContent.trim();document.querySelector('#accept').click()")
        page.wait_for("window.surveyorInitialised === true")
        time.sleep(0.4)
        screenshot = page.call("Page.captureScreenshot", {"format": "png"})
        output.with_suffix(".png").write_bytes(base64.b64decode(screenshot["data"]))
        check["initialised"] = True
        if not (args.live or args.jump or args.upload or args.calibration_only):
            import runpy
            fixture = runpy.run_path(str(ROOT / "tests/test_save_selection.py"))["make_save"]
            saves = data / "fixture_saves"
            saves.mkdir(exist_ok=True)
            fixture(saves, 1, "日常存档")
            fixture(saves, 3, "探索存档")
            page.evaluate("document.querySelector('#settingsButton').click();showSettingsTab('game')")
            page.evaluate(f"document.querySelector('#saveDirectory').value={json.dumps(str(saves))};loadSaveSlots()", await_promise=True)
            report["save_slots_debug"] = page.evaluate(
                f"api('/api/save-slots?directory='+encodeURIComponent({json.dumps(str(saves))}))",
                await_promise=True)
            check["save_names_visible"] = page.evaluate("document.querySelector('#saveSlotSelect').textContent.includes('探索存档')")
            check["unselected_teleport_blocked"] = page.evaluate("document.querySelector('#applyRestorePoint').disabled&&document.querySelector('#readRestorePoint').disabled")
            page.evaluate("document.querySelector('#saveSlotSelect').value='3';document.querySelector('#saveSettings').click()")
            wait_async(page, "api('/api/meta').then(x=>x.settings.save_slot===3)")
            check["selected_save_read"] = page.evaluate("api('/api/restore-point').then(x=>x.portal==='100100000000')", await_promise=True)
            for theme in ("dark", "light"):
                page.evaluate(f"setTheme('{theme}');document.querySelector('#settingsButton').click();showSettingsTab('game')")
                page.wait_for("!document.querySelector('#saveSlotSelect').disabled")
                time.sleep(.5)
                check[f"save_selection_retained_{theme}"] = page.evaluate("document.querySelector('#saveSlotSelect').value==='3'")
                check[f"save_name_label_{theme}"] = page.evaluate("document.querySelector('#saveSlotSelect').closest('.styled-select').querySelector('.styled-select-trigger').textContent.includes('探索存档')")
                report[f"theme_surfaces_{theme}"] = page.evaluate("Object.fromEntries(['.header-card','.sidebar','.detail-card','.results-card','.settings-modal','.modal-overlay'].map(s=>[s,getComputedStyle(document.querySelector(s)).backgroundColor]))")
                if theme == 'dark':
                    check['main_graphite_surfaces'] = all(report[f"theme_surfaces_{theme}"][s] == 'rgb(41, 49, 54)' for s in ('.header-card','.sidebar','.detail-card','.results-card'))
                    check['neutral_settings_overlay'] = page.evaluate("getComputedStyle(document.querySelector('#settingsOverlay .motion-scrim')).backgroundColor==='rgba(13, 18, 25, 0.67)'")
                page.evaluate("document.querySelector('#saveSlotSelect').scrollIntoView({block:'center'})")
                page.evaluate("showCalibration({state:'running',percent:63,message:'internal detail'})")
                check[f"calibration_meter_{theme}"] = page.evaluate("""(()=>{
                    const meter=document.querySelector('#calibrationMeter');
                    return meter.innerText.trim()==='63%' && meter.clientWidth>0 &&
                        document.querySelector('#calibrationProgress').value===63 &&
                        document.querySelector('#calibrationStatus').offsetHeight===0 &&
                        document.querySelector('#calibrationVersion').hidden;
                })()""")
                time.sleep(.3)
                shot=page.call("Page.captureScreenshot", {"format":"png"})
                check[f"calibration_final_{theme}"] = page.evaluate("""(()=>{
                    const bar=document.querySelector('#calibrationProgress');
                    showCalibration({state:'partial',features:{survey:{available:false}},version_label:'demo'});
                    const done=bar.value===100 && !document.querySelector('#calibrationVersion').hidden;
                    showCalibration({state:'error'});
                    const failed=bar.value===0 && document.querySelector('#calibrationMeter').hidden;
                    showCalibration({state:'idle'});
                    return done && failed;
                })()""")
                output.with_name(output.stem+f"_settings_{theme}.png").write_bytes(base64.b64decode(shot["data"]))
                check[f"settings_no_overflow_{theme}"] = page.evaluate("(()=>{const x=document.querySelector('.settings-modal');return x.scrollWidth<=x.clientWidth+1})()")
            page.evaluate("api('/api/settings',{method:'POST',body:JSON.stringify({save_slot:0})})", await_promise=True)
            page.evaluate("document.querySelector('#closeSettings').click();refresh(false)", await_promise=True)
            check["calibration_polling"] = page.evaluate("""(async()=>{
                const original=window.fetch, selected=selectedGamePid, saved=savedGamePid,
                    features=runtimeFeatures, button=document.querySelector('#calibrateRuntime');
                let finish, calls=0;
                const response=value=>new Response(JSON.stringify(value),{status:200});
                window.fetch=(path,...args)=>{
                    if(path==='/api/runtime/calibrate') return new Promise(resolve=>finish=resolve);
                    if(path==='/api/runtime/calibration-progress')
                        return Promise.resolve(response({percent:++calls===1 ? 48 : 18}));
                    return original(path,...args);
                };
                try {
                    selectedGamePid=123;
                    applyRuntimeFeatures();
                    const done=button.onclick();
                    for(let i=0; i<80 && calls<2; i++) await new Promise(r=>setTimeout(r,50));
                    const busy=button.disabled && calls>=2 && document.querySelector('#calibrationProgress').value===48;
                    finish(response({state:'ok',features,version_label:'demo',message:'private details'}));
                    await done;
                    const end=calls;
                    await new Promise(r=>setTimeout(r,500));
                    return busy && calls===end && !button.disabled &&
                        document.querySelector('#calibrationProgress').value===100 &&
                        !document.querySelector('#calibrationStatus').textContent.includes('private details');
                } finally {
                    window.fetch=original; selectedGamePid=selected; savedGamePid=saved;
                    runtimeFeatures=features; showCalibration({state:'idle'}); applyRuntimeFeatures();
                }
            })()""", await_promise=True)
        check["calibration_version_field"] = page.evaluate("!!document.querySelector('#calibrationVersion')")
        process_snapshot = page.evaluate("api('/api/game-processes')", await_promise=True)
        check["process_list_has_pid_paths"] = all(
            isinstance(item.get("pid"), int) and item.get("pid") > 0
            and str(item.get("path", "")).lower().endswith("nms.exe")
            for item in process_snapshot.get("processes", [])
        )
        check["process_unselected_by_default"] = page.evaluate(
            "api('/api/meta').then(x=>x.settings.game_process_pid===0&&"
            "document.querySelector('#gameProcessSelect').value==='0'&&"
            "document.querySelector('#start').disabled)",
            await_promise=True,
        )
        check["legacy_abort_signal"] = page.evaluate("typeof AbortSignal.any==='undefined'")
        for theme in ("dark", "light"):
            page.evaluate(f"setTheme('{theme}')")
            time.sleep(.4)
            shot = page.call("Page.captureScreenshot", {"format": "png"})
            output.with_name(output.stem + f"_{theme}.png").write_bytes(base64.b64decode(shot["data"]))
        page.evaluate("setTheme('dark')")
        check["scanner_motion"] = page.evaluate("(()=>{uiMotion.apply('0.5');const ok=document.documentElement.style.getPropertyValue('--motion-time')==='2';uiMotion.apply('1');return ok&&getComputedStyle(document.querySelector('.ambient')).display==='none'})()")
        for width in (960, 1000, 1280, 1440):
            page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 660, "deviceScaleFactor": 1, "mobile": False})
            check[f"header_controls_{width}"] = page.evaluate("(()=>{const a=document.querySelector('.generation-profile-controls').getBoundingClientRect(),b=document.querySelector('.coordinate-search').getBoundingClientRect(),c=document.querySelector('.window-controls').getBoundingClientRect();return a.right<=b.left&&b.right<=c.left})()")
            shot = page.call("Page.captureScreenshot", {"format": "png"})
            output.with_name(output.stem + f"_{width}.png").write_bytes(base64.b64decode(shot["data"]))
        page.call("Emulation.clearDeviceMetricsOverride")
        page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        page.wait_for("document.documentElement.hasAttribute('data-motion-off')")
        check["reduced_motion"] = page.evaluate("document.documentElement.style.getPropertyValue('--motion-time')==='0'")
        page.call("Emulation.setEmulatedMedia", {"features": []})
        check["unrelated_scroll_no_table_render"] = page.evaluate("(async()=>{const original=renderRows;let count=0;renderRows=()=>count++;try{document.querySelector('.sidebar').dispatchEvent(new Event('scroll'));document.querySelector('.detail-content').dispatchEvent(new Event('scroll'));await new Promise(r=>requestAnimationFrame(r));return count===0}finally{renderRows=original}})()", await_promise=True)
        check["version"] = page.evaluate("api('/api/meta').then(x=>x.version==='v8.4.2-Framework')", await_promise=True)
        page.evaluate("setTheme('transparent');document.querySelector('#transparentThemeEditButton').click()")
        report["transparent_blur_choice"] = page.evaluate("""(async()=>{
            const buttons=[...document.querySelectorAll('#backgroundBlur [data-background-blur]')];
            const initial=buttons[0].classList.contains('selected')&&buttons[0].getAttribute('aria-pressed')==='true';
            buttons[1].click();
            const isSelected=()=>buttons[1].classList.contains('selected')&&buttons[1].getAttribute('aria-pressed')==='true'
                &&!buttons[0].classList.contains('selected')&&buttons[0].getAttribute('aria-pressed')==='false'
                &&getComputedStyle(buttons[1]).backgroundColor!=='rgba(0, 0, 0, 0)';
            const deadline=performance.now()+3000;
            let persisted=false;
            do {
                await new Promise(resolve=>setTimeout(resolve,50));
                if(isSelected()) persisted=(await api('/api/meta')).settings.background_blur===1;
            } while(!persisted && performance.now()<deadline);
            const selected=isSelected();
            document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
            await new Promise(resolve=>setTimeout(resolve,40));
            const closed=!document.querySelector('#transparentThemeOverlay').classList.contains('open');
            return {initial,selected,persisted,closed,overlay:document.querySelector('#transparentThemeOverlay').className,
                buttons:buttons.map(b=>({pressed:b.getAttribute('aria-pressed'),selected:b.classList.contains('selected'),
                    background:getComputedStyle(b).backgroundColor}))};
        })()""", await_promise=True)
        check["transparent_blur_choice"] = (report["transparent_blur_choice"]["initial"]
                                             and report["transparent_blur_choice"]["selected"]
                                             and report["transparent_blur_choice"]["persisted"]
                                             and report["transparent_blur_choice"]["closed"])
        page.evaluate("document.querySelector('#transparentThemeClose').click();setTheme('dark')")
        check["theme_ipc"] = page.evaluate("window.stellarryDesktop.setTitlebarTheme('light').then(()=>true)", await_promise=True)
        check["clipboard"] = page.evaluate("window.stellarryDesktop.clipboardRead().catch(()=>null).then(async saved=>{if(saved===null)return 'skipped: clipboard contains no restorable text';try{await window.stellarryDesktop.clipboardWrite('勘测器Tauri验证');return await window.stellarryDesktop.clipboardRead()==='勘测器Tauri验证';}finally{await window.stellarryDesktop.clipboardWrite(saved)}})", await_promise=True)
        check["styled_menu"] = page.evaluate("(()=>{document.querySelector('#coordinateInput').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:400,clientY:70}));const menu=document.querySelector('.desktop-context-menu');return !!menu&&['复制','粘贴','全选'].every(t=>menu.innerText.includes(t))})()")
        point = page.evaluate("(()=>{const r=document.querySelector('#coordinateInput').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()")
        for event_type in ("mousePressed", "mouseReleased"):
            page.call("Input.dispatchMouseEvent", {"type": event_type, **point, "button": "right", "buttons": 2 if event_type == "mousePressed" else 0, "clickCount": 1})
        check["right_click_menu_visible"] = page.evaluate("(()=>{const m=document.querySelector('.desktop-context-menu');if(!m)return false;const r=m.getBoundingClientRect(),s=getComputedStyle(m);return s.position==='fixed'&&Number(s.zIndex)>=10000&&r.width>100&&r.height>60&&r.top>=0&&r.bottom<=innerHeight&&r.right<=innerWidth&&m.contains(document.elementFromPoint(r.x+r.width/2,r.y+12));})()")
        shot = page.call("Page.captureScreenshot", {"format": "png"})
        output.with_name(output.stem + "_context_menu.png").write_bytes(base64.b64decode(shot["data"]))
        check["menu_without_native_ipc"] = page.evaluate("(async()=>{const source=await(await fetch('/_tauri_bridge.js')).text();const frame=document.createElement('iframe');frame.hidden=true;document.body.append(frame);try{const win=frame.contentWindow;win.document.body.innerHTML='<input id=edit>';win.eval(source);win.document.querySelector('#edit').dispatchEvent(new win.MouseEvent('contextmenu',{bubbles:true,clientX:10,clientY:10}));const menu=win.document.querySelector('.desktop-context-menu');return !!menu&&['复制','粘贴','全选'].every(text=>menu.innerText.includes(text));}finally{frame.remove();}})()", await_promise=True)
        page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
        check["settings_draft_preserved"] = page.evaluate("(async()=>{document.querySelector('#settingsButton').click();const input=document.querySelector('#gamePath'),saved=input.value;input.value='TAURI_DRAFT_CHECK';await refresh(true);const ok=input.value==='TAURI_DRAFT_CHECK';input.value=saved;document.querySelector('#closeSettings').click();return ok})()", await_promise=True)
        check["close_cancel"] = page.evaluate("(()=>{closeBehavior='ask';document.querySelector('#windowClose').click();const shown=document.querySelector('#closeChoiceOverlay').classList.contains('open');document.querySelector('#cancelCloseChoice').click();return shown&&!window.desktopClosing})()")
        check["maximize_toggle"] = page.evaluate("(async()=>{await window.stellarryDesktop.toggleMaximize();await window.stellarryDesktop.toggleMaximize();return true})()", await_promise=True)
        page.evaluate("window.stellarryDesktop.minimizeToTray()", await_promise=True)
        check["tray_keeps_service"] = page.evaluate("api('/api/meta').then(x=>!!x.framework)", await_promise=True)
        page.evaluate("window.__TAURI__.core.invoke('desktop_action',{action:'restoreFromTray'})", await_promise=True)
        for kind in ("detail", "results"):
            page.evaluate(f"window.stellarryDesktop.openPanel('{kind}')", await_promise=True)
            panel = connect_target(port, kind)
            pages.append(panel)
            check[kind + "_window"] = panel.evaluate(f"document.body.dataset.panel==='{kind}'&&!!window.stellarryDesktop")
        page.evaluate("setTheme('light')")
        pages[1].wait_for("document.documentElement.dataset.theme==='light'")
        check["panel_theme_sync"] = True
        if os.environ.get("SURVEY_QA_BACKGROUND"):
            video = Path(os.environ["SURVEY_QA_BACKGROUND"]).resolve(strict=True)
            import sqlite3
            from contextlib import closing
            database = Path(page.evaluate("activeDatabasePath"))
            previous = output.parent / "previous"
            old_db = previous / "user_data" / Path(*database.parts[-5:])
            old_db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(old_db)) as dst:
                src.backup(dst)
            page.evaluate("window.folderPicker=stellarryDesktop.chooseLegacyDirectory;stellarryDesktop.chooseLegacyDirectory=async()=>"+json.dumps(str(previous))+";$('#browseLegacyDirectory').click()")
            page.wait_for("$('#legacyDatabaseSelect').value==="+json.dumps(str(old_db)))
            page.evaluate("stellarryDesktop.chooseLegacyDirectory=folderPicker;$('#importLegacyDatabase').click()")
            page.wait_for("$('#legacyDatabaseStatus').textContent.includes('新增 0 条')")
            active_database = Path(page.evaluate("activeDatabasePath"))
            import_status = page.evaluate("$('#legacyDatabaseStatus').textContent")
            check["database_folder_import_path_visible"] = str(active_database) in import_status
            check["database_folder_import_no_copy"] = not (active_database.parent / "导入原库").exists()
            check["database_folder_import"] = True
            page.evaluate("$('#settingsButton').click();showSettingsTab('appearance');$('#customThemeEditButton').click()")
            time.sleep(.5)
            output.with_name("custom-editor.png").write_bytes(base64.b64decode(page.call("Page.captureScreenshot", {"format":"png"})["data"]))
            page.evaluate("$('#customAccentColorCode').value='#339944';$('#customAccentColorCode').dispatchEvent(new Event('input'));$('#applyCustomTheme').click()")
            wait_async(page, "api('/api/meta').then(x=>x.settings.theme==='custom'&&x.settings.custom_accent_color==='#339944')")
            for panel in pages[1:]:
                panel.wait_for("document.documentElement.style.getPropertyValue('--accent')==='#339944'")
            check["custom_theme_panels"] = True
            page.evaluate("$('#edgeBrightness').value=31;for(const e of ['input','change'])$('#edgeBrightness').dispatchEvent(new Event(e))")
            wait_async(page,"api('/api/meta').then(x=>x.settings.edge_brightness.custom===31)")
            check["theme_edit_alignment"] = page.evaluate("""[...document.querySelectorAll('.theme-option-wrap')].every(w=>{
                const r=w.getBoundingClientRect(), b=w.querySelector('.theme-edit-button').getBoundingClientRect();
                return b.width>0 && Math.abs(r.top+r.height/2-b.top-b.height/2)<1 && Math.abs(r.right-b.right-9)<1;
            })""")
            page.evaluate("""$('#transparentThemeEditButton').click();
                for(const [id,v] of Object.entries({cardSurfaceOpacity:23,transparentTextColorCode:'#182838',transparentAccentColorCode:'#EF9540'})){
                  const input=$('#'+id); input.value=v; input.dispatchEvent(new Event('input'));
                }""")
            check["transparent_dark_text_preview"] = page.evaluate("document.documentElement.hasAttribute('data-dark-glass-text')&&getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()==='#EF9540'")
            page.evaluate("$('#cancelTransparentTheme').click()")
            check["transparent_color_cancel"] = page.evaluate("$('#transparentTextColorCode').value==='#F1F6FA'&&$('#transparentAccentColorCode').value==='#39C5BB'")
            check["cancel_theme"] = page.evaluate("document.documentElement.dataset.theme==='custom'&&$('#edgeBrightness').value==='31'&&$('#cardSurfaceOpacity').value!=='23'")
            page.evaluate("$('#transparentThemeEditButton').click();window.savedPicker=stellarryDesktop.chooseBackground;stellarryDesktop.chooseBackground=async()=>"+json.dumps(str(video))+";$('#chooseThemeBackground').click()")
            for panel in pages:
                panel.wait_for("$('#themeBackgroundVideo').readyState>=2&&!$('#themeBackgroundVideo').paused&&$('#themeBackgroundVideo').videoWidth>0")
            check["video_playback_panels"] = True
            check["default_video_muted"] = page.evaluate("$('#themeBackgroundVideo').muted&&$('#videoSound .selected').dataset.videoMuted==='true'")
            page.evaluate("$('[data-video-muted=false]').click()")
            page.wait_for("!$('#themeBackgroundVideo').muted&&$('#videoSound .selected').dataset.videoMuted==='false'")
            for panel in pages[1:]:
                panel.wait_for("$('#themeBackgroundVideo').muted&&$('#videoSound .selected').dataset.videoMuted==='false'")
            check["only_main_unmuted"] = True
            page.evaluate("$('#cancelTransparentTheme').click();$('#transparentThemeEditButton').click()")
            check["cancel_video_sound"] = page.evaluate("$('#themeBackgroundVideo').muted&&$('#videoSound .selected').dataset.videoMuted==='true'")
            page.evaluate("$('[data-video-muted=false]').click()")
            second = output.parent / video.name
            if not second.exists():
                import shutil
                shutil.copyfile(video, second)
            old_url = page.evaluate("$('#themeBackgroundVideo').src")
            page.evaluate("stellarryDesktop.chooseBackground=async()=>"+json.dumps(str(second))+";$('#chooseThemeBackground').click()")
            page.wait_for("$('#themeBackgroundVideo').src!=="+json.dumps(old_url)+"&&$('#themeBackgroundVideo').readyState>=2")
            check["same_filename_switch"] = True
            page.evaluate("""for(const [id,v] of Object.entries({cardSurfaceOpacity:63,buttonSurfaceOpacity:71,transparentTextColorCode:'#FFEEDD',transparentAccentColorCode:'#FF9944'})){
                const input=$('#'+id); input.value=v; input.dispatchEvent(new Event('input'));
            }""")
            time.sleep(.5)
            for panel, name in zip(pages, ("main","detail","results")):
                check["transparent_panels_"+name] = panel.evaluate("""(()=>{
                  const bg=s=>getComputedStyle($(s)).backgroundColor;
                  const root=getComputedStyle(document.documentElement);
                  return root.getPropertyValue('--text').trim()==='#FFEEDD' && root.getPropertyValue('--accent').trim()==='#FF9944'
                    && ['.detail-card','.results-card'].every(s=>bg(s)==='rgba(19, 36, 39, 0.63)');
                })()""")
            check["transparent_inputs"] = page.evaluate("""['.generation-profile-controls','.coordinate-search','.grade-rail','.table-shell','.table-shell thead th']
                .every(s=>getComputedStyle($(s)).backgroundColor==='rgba(17, 37, 40, 0.71)')""")
            output.with_name("transparent-editor.png").write_bytes(base64.b64decode(page.call("Page.captureScreenshot", {"format":"png"})["data"]))
            check["video_range"] = page.evaluate("fetch($('#themeBackgroundVideo').src,{headers:{Range:'bytes=5-16'}}).then(async r=>r.status===206&&(await r.arrayBuffer()).byteLength===12)",await_promise=True)
            page.evaluate("stellarryDesktop.chooseBackground=savedPicker;$('#applyTransparentTheme').click()")
            wait_async(page,"api('/api/meta').then(x=>x.settings.theme==='transparent'&&!!x.settings.background_path&&x.settings.background_video_muted===false)")
            page.evaluate("location.reload()")
            page.wait_for("window.surveyorInitialised===true&&document.querySelector('#themeBackgroundVideo')?.readyState>=2")
            check["video_reloaded"] = True
            check["transparent_colors_saved"] = page.evaluate("$('#transparentTextColorCode').value==='#FFEEDD'&&$('#transparentAccentColorCode').value==='#FF9944'")
            output.with_name("transparent-main.png").write_bytes(base64.b64decode(page.call("Page.captureScreenshot", {"format":"png"})["data"]))
            check["video_sound_saved"] = page.evaluate("$('#videoSound .selected').dataset.videoMuted==='false'")
            page.evaluate("$('#settingsButton').click();showSettingsTab('appearance');$('#transparentThemeEditButton').click();$('[data-video-muted=true]').click()")
            check["remute_video"] = page.evaluate("$('#themeBackgroundVideo').muted&&$('#videoSound .selected').dataset.videoMuted==='true'")
            page.evaluate("$('#clearThemeBackground').click()")
            for panel in pages:
                panel.wait_for("!$('#themeBackgroundVideo').hasAttribute('src')&&!$('#themeBackground').classList.contains('has-media')")
            check["video_cleared"] = True
            encoded = page.evaluate("""(async()=>{
                const mime='video/mp4;codecs=avc1.42001E';
                if(!MediaRecorder.isTypeSupported(mime)) return '';
                const c=document.createElement('canvas'),ctx=c.getContext('2d'),stream=c.captureStream(15);
                const recorder=new MediaRecorder(stream,{mimeType:mime}),chunks=[];
                recorder.ondataavailable=e=>chunks.push(e.data);
                const stopped=new Promise(resolve=>recorder.onstop=resolve);
                recorder.start();
                for(let i=0;i<12;i++){
                    ctx.fillStyle=`rgb(30,${10*i},90)`;ctx.fillRect(0,0,c.width,c.height);
                    await new Promise(r=>setTimeout(r,70));
                }
                recorder.stop();await stopped;stream.getTracks().forEach(t=>t.stop());
                const reader=new FileReader();
                return new Promise(resolve=>{reader.onload=()=>resolve(reader.result.split(',')[1]);reader.readAsDataURL(new Blob(chunks))});
            })()""",await_promise=True)
            if encoded:
                mp4 = output.parent / "视频 测试.mp4"
                mp4.write_bytes(base64.b64decode(encoded))
                page.evaluate("window.savedPicker=stellarryDesktop.chooseBackground;stellarryDesktop.chooseBackground=async()=>"+json.dumps(str(mp4))+";$('#chooseThemeBackground').click()")
                page.wait_for("$('#themeBackgroundVideo').readyState>=2&&!$('#themeBackgroundVideo').paused&&$('#themeBackgroundVideo').videoWidth>0")
                check["mp4_playback"] = True
                page.evaluate("stellarryDesktop.chooseBackground=savedPicker;$('#clearThemeBackground').click()")
                page.wait_for("!$('#themeBackgroundVideo').hasAttribute('src')")
            page.evaluate("$('#transparentThemeClose').click();$('.theme-option[data-theme-choice=light]').click();$('#closeSettings').click()")
        page.evaluate("document.querySelector('#settingsButton').click();showSettingsTab('appearance');document.querySelector('#languageSelect').value='en';document.querySelector('#languageSelect').dispatchEvent(new Event('change'))")
        page.wait_for("document.querySelector('#start').textContent.trim().endsWith('Start survey')")
        pages[1].wait_for("document.documentElement.lang==='en'")
        pages[2].wait_for("document.documentElement.lang==='en'")
        check["english_panel_sync"] = True
        if args.package:
            check["native_english_menus"] = page.evaluate("window.__TAURI__.core.invoke('desktop_action',{action:'setLanguage',value:'en'}).then(()=>true)", await_promise=True)
        check["english_header_no_overlap"] = page.evaluate("(()=>{const a=document.querySelector('.generation-profile-controls').getBoundingClientRect(),b=document.querySelector('.coordinate-search').getBoundingClientRect(),c=document.querySelector('.window-controls').getBoundingClientRect();return a.right<=b.left&&b.right<=c.left})()")
        wait_async(page, "!document.querySelector('#saveSlotSelect').disabled")
        page.evaluate("document.querySelector('#saveSettings').click()")
        wait_async(page, "api('/api/meta').then(x=>x.settings.language==='en')")
        check["english_startup_bootstrap"] = page.evaluate("fetch('/').then(x=>x.text()).then(x=>x.includes('window.surveyorInitialLanguage=\"en\"'))", await_promise=True)
        check["english_pause_resume_dispatch"] = page.evaluate("""(async()=>{
          const originalApi=api, originalRefresh=refresh, paused=lastScanPaused, calls=[];
          try {
            api=async path=>{calls.push(path);return {};}; refresh=async()=>{};
            lastScanPaused=false;await document.querySelector('#pause').onclick();
            lastScanPaused=true;await document.querySelector('#pause').onclick();
            return calls.join(',')==='/api/scan/pause,/api/scan/resume';
          } finally {api=originalApi;refresh=originalRefresh;lastScanPaused=paused;}
        })()""", await_promise=True)
        page.evaluate("localStorage.setItem('surveyor-language','zh-CN')")
        page.call("Page.reload")
        page.wait_for("window.surveyorInitialised===true&&window.surveyorI18n.language==='en'")
        check["saved_language_overrides_browser_cache"] = True
        page.evaluate("document.querySelector('#settingsButton').click();showSettingsTab('appearance')")
        wait_async(page, "!document.querySelector('#saveSlotSelect').disabled")
        time.sleep(.3)
        check["english_settings_no_overflow"] = page.evaluate("(()=>{const x=document.querySelector('.settings-modal');return x.scrollWidth<=x.clientWidth+1})()")
        shot = page.call("Page.captureScreenshot", {"format":"png"})
        output.with_name(output.stem+"_english.png").write_bytes(base64.b64decode(shot["data"]))
        page.evaluate("window.surveyorI18n.setLanguage('zh-CN')")
        page.wait_for("document.querySelector('#start').textContent.trim().endsWith('开始勘测')")
        check["chinese_roundtrip"] = page.evaluate("document.querySelector('#saveSettings').textContent.trim()==='保存并完成'")
        page.evaluate("document.querySelector('#saveSettings').click()")
        wait_async(page, "api('/api/meta').then(x=>x.settings.language==='zh-CN')")
        page.evaluate("activeGrade='S';panelChannel.postMessage({type:'grade',grade:'S'})")
        pages[2].wait_for("activeGrade==='S'")
        check["panel_grade_sync"] = True
        check["secondary_controls"] = page.evaluate("!!document.querySelector('#secondaryModeToggle')&&!!document.querySelector('#secondaryFilterSelect')")
        if not any((args.live,args.jump,args.upload,args.calibration_only,args.delete)):
            check["pin_restore"] = page.evaluate("""(async()=>{
                const pin=document.querySelector('#pinWindowButton');
                await pin.onclick();const active=pin.getAttribute('aria-pressed');
                await pin.onclick();return active==='true'&&pin.getAttribute('aria-pressed')==='false';
            })()""",await_promise=True)
            page.evaluate("document.querySelector('#scoringProfileSelect').value='v2.0';document.querySelector('#scoringProfileSelect').dispatchEvent(new Event('change'))")
            page.wait_for("window.frameworkMeta.settings.scoring_profile==='v2.0' && window.currentGrades[0].name==='EX'")
            check["v20_profile"] = True
            if args.package:
                check["package_v20_only"] = page.evaluate(
                    "Array.from(document.querySelector('#scoringProfileSelect').options).map(x=>x.value).filter(x=>!x.startsWith('__')).join(',')==='v2.0'"
                )
            check["fold_layout"] = page.evaluate("""(()=>{
                const toggle=document.querySelector('[aria-controls="parameterFields"]');
                const fields=document.querySelector('#parameterFields');
                toggle.click();
                const ok=!fields.inert&&fields.contains(document.querySelector('.scan-controls'))&&
                     !fields.contains(document.querySelector('#start'))&&document.querySelector('#categoryGrid').inert;
                toggle.click();
                return ok&&fields.inert&&!document.querySelector('#categoryGrid').inert;
            })()""")
            page.evaluate("""renderDetail({galaxy:1,portal:'1092FC199985',slot:0,planet_size:2,generated_at_ns:Date.now()*1e6,
              position:{x:0,y:0,z:0},generation:{planet_name:'测试 · Atlas',category:'标A',grade:'EX',score:103,
              score_flags:0,score_flags_known_mask:274877906943,moon_count:0,space_sky_colour_set_raw:0,
              space_sky_colour_index:0,system_sun_count:1,conflict_level:1,has_rings:false,
              grass_colour_family:'Green',leaf_colour_family:'Green',sea_level:30,underwater_decoration_display:'CRYSTALS',
              scoring_profile:'v2.0',scoring_system:'earth',scoring_system_label:'类地',scoring_tag:'R',scoring_tag_color:'#84A740',
              available_scoring_systems:[{id:'earth',label:'类地'},{id:'paradise',label:'乐土'}]}},true)""")
            page.wait_for("!document.querySelector('.detail-favorite').disabled")
            check["badge_layout"] = page.evaluate("""(()=>{
                const r=id=>document.querySelector(id).getBoundingClientRect();
                return r('#popoutDetail').right<=r('#detailGradeTag').left&&r('#detailGradeTag').right<=r('#detailBadge').left
                &&r('#detailGradeTag').width===32&&r('#detailBadge').bottom<=r('#detailActionRow').top+1
                &&document.querySelector('#detailBadge').classList.contains('score-switchable');
            })()""")
            check["favorite_add"] = page.evaluate("""(async()=>{await document.querySelector('.detail-favorite').onclick();
                await setFavorites(true);return favoriteRows.length===1&&favoriteRows[0].portal==='1092FC199985'})()""",await_promise=True)
            check["png_blob"] = page.evaluate("detailPngBlob().then(b=>b.type==='image/png'&&b.size>2000)",await_promise=True)
            check["xlsx_blob"] = page.evaluate("archiveRequest('export',{favorites:true}).then(b=>b.size>500)",await_promise=True)
            check["native_export_allowed"] = page.evaluate(
                "window.__TAURI__.core.invoke('save_export',{name:'invalid.txt',data:[1]}).then(()=>false,e=>String(e).includes('不支持'))",
                await_promise=True)
            check["select_labels"] = page.evaluate("""[...document.querySelectorAll('select')].every(s=>
                s.inert && s.tabIndex===-1 && !s.labels.length && s.nextElementSibling?.classList.contains('styled-select-trigger'))""")
            check["grade_ink"] = page.evaluate("$('#detailBadge').dataset.defaultGrade==='#FFD966'&&!!getComputedStyle($('#detailBadge')).getPropertyValue('--grade-ink')")
            for scope, panel in (("main", page), ("results", pages[2])):
                check["pager_" + scope] = panel.evaluate("""(()=>{
                  const oldRows=favoriteRows, oldView=favoritesView, size=capacity();
                  try {
                    favoritesView=true;
                    favoriteRows=Array.from({length:size*10+1},(_,i)=>({...currentDetailRow,portal:String(i).padStart(12,'0')}));
                    renderRows();
                    const nav=$('#resultPager'), shell=$('.table-shell');
                    if(!nav.offsetHeight||shell.scrollHeight>shell.clientHeight+1) return false;
                    nav.lastElementChild.click();
                    if(+$('#resultRows tr').dataset.index!==size) return false;
                    nav.querySelector('[aria-label]').click();
                    const input=nav.querySelector('input');
                    input.value=11;
                    input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));
                    if(+$('#resultRows tr').dataset.index!==10*size) return false;
                    favoriteRows.pop();renderRows();
                    return nav.lastElementChild.disabled && +$('#resultRows tr').dataset.index===9*size;
                  } finally { favoriteRows=oldRows; favoritesView=oldView;goToPage(1); }
                })()""")
            if args.save_exports:
                from PIL import Image
                from openpyxl import load_workbook
                png = output.parent / "星球详情.png"
                xlsx = output.parent / "星球档案.xlsx"
                save_test_export(page, process.pid, "#exportDetailPng", png)
                with Image.open(png) as image:
                    check["png_saved"] = image.format=="PNG" and image.width>500 and image.height>100
                    image.verify()
                save_test_export(page, process.pid, "#exportResultsExcel", xlsx)
                book = load_workbook(xlsx, read_only=True)
                try:
                    check["xlsx_saved"] = book.active["G2"].value=="1092FC199985"
                finally:
                    book.close()
                detail, results_panel = pages[1:3]
                row = json.dumps(page.evaluate("currentDetailRow"))
                detail.evaluate(f"renderDetail({row},true,false)")
                results_panel.evaluate("setFavorites(true)", await_promise=True)
                detail.wait_for("$('#exportDetailPng').offsetWidth>0")
                results_panel.wait_for("$('#exportResultsExcel').offsetWidth>0&&favoriteRows.length===1")
                panel_png = output.parent / "独立详情.png"
                panel_sheet = output.parent / "独立收录.xlsx"
                save_test_export(detail, process.pid, "#exportDetailPng", panel_png)
                with Image.open(panel_png) as image:
                    check["panel_png_saved"] = image.format=="PNG" and image.width>500 and image.height>100
                    image.verify()
                save_test_export(results_panel, process.pid, "#exportResultsExcel", panel_sheet)
                book = load_workbook(panel_sheet, read_only=True)
                try:
                    check["panel_xlsx_saved"] = book.active["G2"].value=="1092FC199985"
                finally:
                    book.close()
                    results_panel.evaluate("setFavorites(false)", await_promise=True)
            shot=page.call("Page.captureScreenshot",{"format":"png"})
            output.with_name(output.stem+"_archive.png").write_bytes(base64.b64decode(shot["data"]))
            page.evaluate("setFavorites(false)",await_promise=True)
            check["score_round_trip"] = page.evaluate("""(async()=>{
                const badge=document.querySelector('#detailBadge');
                await badge.onclick();
                if(currentDetailRow.generation.scoring_system!=='paradise'||!document.querySelector('#detailGradeTag').hidden) return false;
                await badge.onclick();
                return currentDetailRow.generation.scoring_system==='earth'&&currentDetailPreview;
            })()""",await_promise=True)
            if not args.package:
                page.evaluate("document.querySelector('#scoringProfileSelect').value='v1.6.8';document.querySelector('#scoringProfileSelect').dispatchEvent(new Event('change'))")
                page.wait_for("window.frameworkMeta.settings.scoring_profile==='v1.6.8'")
        db_layout_path = Path(page.evaluate("api('/api/meta').then(x=>x.database_path)", await_promise=True)).resolve()
        check["database_layout"] = db_layout_path.is_relative_to(data.resolve()) and "Nromal" in db_layout_path.parts and db_layout_path.name == "finder.sqlite3"
        if args.delete:
            from Stellarry_GNAT.user_data.database import SurveyDatabase
            meta = page.evaluate("api('/api/meta')", await_promise=True)
            database_path = Path(meta["database_path"]).resolve()
            assert database_path.is_relative_to(data.resolve())
            database = SurveyDatabase(database_path)
            try:
                for galaxy in (0, 7):
                    database.reserve(galaxy, "000100000001")
                    database.commit(galaxy, "000100000001", [dict(
                        portal=f"{slot+1}00100000001", slot=slot, planet_size=2,
                        position=dict(x=1,y=2,z=3), generation=dict(score=100,grade=grade),
                    ) for slot, grade in enumerate(("A","S","A"))])
                page.evaluate("refresh(false)", await_promise=True)
                page.wait_for("!refreshing&&results.length===3")
                check["idle_no_list_refresh"] = page.evaluate("(async()=>{const original=window.fetch;let count=0;window.fetch=(...args)=>{if(String(args[0]).includes('/api/results'))count++;return original(...args)};try{await new Promise(r=>setTimeout(r,2300));return count===0}finally{window.fetch=original}})()", await_promise=True)
                page.evaluate("document.querySelector('#gradeRail [data-grade=\"A\"]').click();selectResult('100100000001')", await_promise=True)
                page.wait_for("currentDetailRow?.portal==='100100000001'")
                check["failed_preview_restores_button"] = page.evaluate("""(async()=>{
                    const original=window.fetch, button=document.querySelector('#generateFullDetail');
                    const label=button.textContent, input=document.querySelector('#coordinateInput');
                    const prior=input.value;
                    let requests=0;
                    window.fetch=(path,...rest)=>{
                        if(path!=='/api/coordinate-preview') return original(path,...rest);
                        requests++;
                        return Promise.reject(new Error('preview test failure'));
                    };
                    try {
                        input.value=currentDetailRow.portal;
                        document.querySelector('#coordinateSearchForm').requestSubmit();
                        await new Promise(resolve=>setTimeout(resolve,100));
                        return requests===1 && !previewLoading && button.isConnected &&
                            button.textContent===label && button.disabled===!!button.dataset.featureBlocked;
                    } finally {window.fetch=original;input.value=prior;}
                })()""", await_promise=True)
                def single_menu():
                    page.evaluate("document.querySelector('tr[data-portal=\"100100000001\"]').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:800,clientY:700}))")
                    page.wait_for("document.querySelector('.desktop-context-menu')?.innerText.includes('删除该星球数据')")
                    page.evaluate("document.querySelector('.desktop-context-menu button').click()")
                    page.wait_for("!!document.querySelector('.record-delete-dialog')")
                single_menu()
                page.evaluate("setTheme('dark')")
                check["delete_dialog_dark_theme"] = page.evaluate("getComputedStyle(document.querySelector('.record-delete-dialog')).backgroundColor==='rgb(41, 49, 54)'")
                page.evaluate("setTheme('light')")
                page.evaluate("document.querySelector('[data-cancel]').click()")
                check["delete_cancel"] = database.stats(0)["planets"] == 3
                single_menu()
                page.evaluate("document.querySelector('[data-confirm]').click()")
                page.wait_for("results.length===2&&!currentDetailRow")
                check["single_deleted"] = database.stats(0)["planets"] == 2
                check["deleted_detail_empty_state"] = page.evaluate("document.querySelector('#detailContent').classList.contains('empty-state')&&!!document.querySelector('#detailContent .planet-orbit')&&document.querySelector('#detailContent h3').textContent==='选择一颗星球查看完整档案'&&document.querySelector('#detailNativeJump').disabled")
                pages[1].wait_for("!currentDetailRow&&document.querySelector('#detailContent').classList.contains('empty-state')&&!!document.querySelector('#detailContent .planet-orbit')")
                check["deleted_detail_panel_empty_state"] = True
                empty_shot = page.call("Page.captureScreenshot", {"format":"png"})
                output.with_name(output.stem + "_empty_detail.png").write_bytes(base64.b64decode(empty_shot["data"]))
                check["single_dedup_released"] = database.reserve(0,"000100000001")
                pages[2].wait_for("results.length===2")
                check["delete_panel_sync"] = True
                page.evaluate("document.querySelector('#gradeRail [data-grade=\"A\"]').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:900,clientY:520}))")
                page.wait_for("document.querySelector('.desktop-context-menu')?.innerText.includes('删除该等级所有数据')")
                page.evaluate("document.querySelector('.desktop-context-menu button').click()")
                page.wait_for("!!document.querySelector('[data-confirm]')")
                page.evaluate("document.querySelector('[data-confirm]').click()")
                page.wait_for("results.length===1")
                check["grade_deleted"] = database.stats(0)["planets"] == 1
                check["other_galaxy_untouched"] = database.stats(7)["planets"] == 3
                pages[2].wait_for("results.length===1")
                shot = page.call("Page.captureScreenshot", {"format":"png"})
                output.with_suffix(".png").write_bytes(base64.b64decode(shot["data"]))
            finally:
                database.close()
        if args.secondary:
            meta = page.evaluate("api('/api/meta')", await_promise=True)
            from Stellarry_GNAT.user_data.database import SurveyDatabase
            source_path = Path(meta["database_path"]).resolve()
            assert source_path.is_relative_to(data.resolve())
            source_database = SurveyDatabase(source_path)
            try:
                galaxy_index = int(meta["settings"]["galaxy"]) - 1
                source_system = "000100000001"
                source_database.reserve(galaxy_index, source_system)
                source_database.commit(galaxy_index, source_system, [
                    dict(
                        portal=f"{slot + 1}00100000001", slot=slot, planet_size=2,
                        position=dict(x=slot, y=2, z=3),
                        generation=dict(score=120 - slot, grade="SSS"),
                    )
                    for slot in range(3)
                ])
            finally:
                source_database.close()
            page.evaluate("refresh(false)", await_promise=True)
            page.wait_for("!refreshing&&results.length===3")
            check["secondary_source_seeded"] = True
            identifier = f"qa.secondary.{time.time_ns()}"
            template = output.parent / "secondary_ui_template.json"
            template.write_text(json.dumps({"schema":"stellarry-gnat-secondary-filter-v1",
                "id":identifier,"label":"界面二筛验证","scoring_profile":meta["settings"]["scoring_profile"],
                "primary_filter":meta["settings"]["search_filter"],
                "rule":{"field":"score","op":"gte","value":-100}}), encoding="utf-8")
            page.evaluate(f"(async()=>{{const original=window.stellarryDesktop.chooseFrameworkTemplate;window.stellarryDesktop.chooseFrameworkTemplate=async()=>{json.dumps(str(template))};try{{const select=document.querySelector('#secondaryFilterSelect');select.value='__import__';await select.onchange()}}finally{{window.stellarryDesktop.chooseFrameworkTemplate=original}}}})()", await_promise=True)
            check["secondary_import"] = page.evaluate(f"document.querySelector('#secondaryFilterSelect').value==={json.dumps(identifier)}")
            if not check["secondary_import"]:
                report["secondary_import_diagnostics"] = page.evaluate("""(async()=>({
                  toast:document.querySelector('#toast')?.textContent||'',
                  selected:document.querySelector('#secondaryFilterSelect')?.value||'',
                  templates:(await api('/api/meta')).framework.secondary.map(item=>({id:item.id,label:item.label}))
                }))()""", await_promise=True)
            page.evaluate("(async()=>{const toggle=document.querySelector('#secondaryModeToggle');toggle.checked=true;await toggle.onchange()})()", await_promise=True)
            check["secondary_db_switch"] = page.evaluate("api('/api/meta').then(x=>x.settings.secondary_enabled&&x.database_path.includes('界面二筛验证'))", await_promise=True)
            check["secondary_start_available_without_game_calibration"] = page.evaluate(
                "!document.querySelector('#start').disabled"
            )
            page.evaluate("document.querySelector('#start').click()")
            try:
                wait_async(page,"api('/api/meta').then(x=>!x.secondary.running&&x.secondary.processed>0)", timeout=60)
            except TimeoutError:
                report["secondary_run_diagnostics"] = page.evaluate("""(async()=>({
                  buttonDisabled:document.querySelector('#start').disabled,
                  status:document.querySelector('#secondaryStatus')?.textContent||'',
                  toast:document.querySelector('#toast')?.textContent||'',
                  meta:await api('/api/meta')
                }))()""", await_promise=True)
                raise
            check["secondary_run"] = page.evaluate("api('/api/meta').then(x=>!x.secondary.error&&x.secondary.accepted>0)", await_promise=True)
            page.evaluate("refresh(false,true)", await_promise=True)
            check["secondary_rows"] = page.evaluate("results.length>0")
            page.evaluate("document.querySelector('#deleteSecondaryFilter').onclick()", await_promise=True)
            check["secondary_delete"] = page.evaluate(f"api('/api/meta').then(x=>!x.settings.secondary_enabled&&x.framework.secondary.every(item=>item.id!=={json.dumps(identifier)}))", await_promise=True)
            check["primary_rows_retained"] = page.evaluate("results.length>0")
        check["partial_feature_gating"] = page.evaluate("(()=>{const original=runtimeFeatures,oldSelected=selectedGamePid,oldSaved=savedGamePid;const start=document.querySelector('#start');const search=document.querySelector('#coordinateSearchButton');try{selectedGamePid=savedGamePid=1;runtimeFeatures={survey:{available:true},full_preview:{available:false,reason:'预览检查未通过'}};start.disabled=false;applyRuntimeFeatures();return !start.disabled&&search.disabled&&search.title==='预览检查未通过'}finally{runtimeFeatures=original;selectedGamePid=oldSelected;savedGamePid=oldSaved;applyRuntimeFeatures()}})()")
        if args.live or args.jump or args.upload or args.calibration_only:
            if args.game_pid:
                page.evaluate("document.querySelector('#settingsButton').click();showSettingsTab('game')")
                page.wait_for("!document.querySelector('#saveSlotSelect').disabled")
                page.evaluate("loadGameProcesses(0)", await_promise=True)
                selected = page.evaluate("""(pid=>{
                  const control=document.querySelector('#gameProcessSelect');
                  control.value=String(pid);
                  control.dispatchEvent(new Event('change',{bubbles:true}));
                  return Array.from(control.options).some(option=>Number(option.value)===pid);
                })(PID)""".replace("PID", str(args.game_pid)))
                if not selected:
                    raise RuntimeError(f"Requested game PID {args.game_pid} is not listed")
                check["game_process_choice_shows_pid"] = page.evaluate(
                    "document.querySelector('#gameProcessSelect').selectedOptions[0].textContent.includes("
                    + json.dumps(f"PID {args.game_pid}") + ")"
                )
                if args.calibration_only:
                    check["unsaved_process_calibration_enabled"] = page.evaluate(
                        "!document.querySelector('#calibrateRuntime').disabled"
                    )
                else:
                    page.evaluate("document.querySelector('#saveSettings').click()")
                    wait_async(page, f"api('/api/meta').then(x=>x.settings.game_process_pid==={args.game_pid})")
                    check["game_process_saved"] = True
            page.evaluate("document.querySelector('#settingsOverlay').classList.add('open');showSettingsTab('game')")
            page.evaluate("document.querySelector('#gameProcessSelect').value=String(selectedGamePid);document.querySelector('#gameProcessSelect').dispatchEvent(new Event('change',{bubbles:true}))")
            if args.use_verified_session:
                features = page.evaluate("api('/api/meta').then(x=>x.runtime_features)", await_promise=True)
                report["reused_features"] = features
                check["verified_features"] = all(features.get(k, {}).get("available") for k in
                                                ("survey", "full_preview", "upload_status", "restore_reload"))
                if not check["verified_features"]:
                    raise RuntimeError("已有校准记录未通过当前功能验证")
            else:
                wait_async(page, "!document.querySelector('#calibrateRuntime').disabled")
                page.evaluate("document.querySelector('#calibrateRuntime').click()")
                page.wait_for("!document.querySelector('#calibrateRuntime').disabled", timeout=180)
                calibration = page.evaluate("api('/api/meta').then(x=>x.calibration)", await_promise=True)
                report["calibration"] = calibration
                check["calibration"] = calibration.get("state") == "ok"
                if not check["calibration"]:
                    raise RuntimeError(calibration.get("message", "游戏校准失败"))
                check["calibrated_version_visible"] = page.evaluate("!document.querySelector('#calibrationVersion').hidden && document.querySelector('#calibrationVersion').textContent.length>0")
            page.evaluate("document.querySelector('#closeSettings').click()")
        if args.upload:
            page.evaluate("document.querySelector('#galaxy').value='1';document.querySelector('#coordinateInput').value='40ED1FB427E9';document.querySelector('#coordinateSearchForm').requestSubmit()")
            page.wait_for("!previewLoading&&currentDetailRow?.portal==='40ED1FB427E9'", timeout=90)
            check["upload_preview"] = page.evaluate("!!document.querySelector('#calibrateUploadStatus')&&!!currentDetailRow.generation.full_detail_contract")
            before = page.evaluate("JSON.stringify(currentDetailRow.generation.full_detail_contract)")
            page.evaluate("document.querySelector('#calibrateUploadStatus').click()")
            page.wait_for("!document.querySelector('#calibrateUploadStatus').disabled", timeout=60)
            report["upload"] = page.evaluate("({portal:currentDetailRow.portal,galaxy:currentDetailRow.galaxy,status:currentDetailRow.generation.planet_upload_status,query_state:currentDetailRow.generation.planet_upload_query_state,evidence:currentDetailRow.generation.planet_upload_evidence,toast:document.querySelector('#toast').textContent})")
            check["not_false_uploaded"] = report["upload"]["status"] in ("NOT_UPLOADED", "PENDING_OR_UNAVAILABLE")
            check["native_upload_evidence"] = report["upload"]["evidence"] == "NATIVE_DISCOVERY_UI_RECORD"
            check["preview_retained"] = before == page.evaluate("JSON.stringify(currentDetailRow.generation.full_detail_contract)")
            pages[1].wait_for("currentDetailRow?.portal==='40ED1FB427E9'&&!!document.querySelector('#calibrateUploadStatus')")
            check["upload_panel_sync"] = pages[1].evaluate("currentDetailRow.generation.planet_upload_status") == report["upload"]["status"]
            shot = page.call("Page.captureScreenshot", {"format": "png"})
            output.with_suffix(".png").write_bytes(base64.b64decode(shot["data"]))
        if args.live:
            if args.threaded or args.manual_refresh:
                page.evaluate("document.querySelector('#settingsButton').click()")
                if args.threaded:
                    page.evaluate("if(!multithreadingEnabled) document.querySelector('#multithreadingToggle').click()")
                    wait_async(page, "api('/api/meta').then(x=>x.settings.multithreading_enabled===true)")
                if args.manual_refresh:
                    page.evaluate("""document.querySelector('[data-refresh-choice="manual"]').click()""")
                    wait_async(page, "api('/api/meta').then(x=>x.settings.refresh_mode==='manual')")
                page.evaluate("document.querySelector('#closeSettings').click()")
            page.evaluate("document.querySelector('#minimumInput').value='-100';document.querySelector('#start').click()")
            page.wait_for("lastScanRunning===true", timeout=60)
            if args.measure_speed:
                origin = page.evaluate("location.origin")
                if not origin.startswith("http://127.0.0.1:"):
                    raise RuntimeError("Unexpected test service origin")
                def sample():
                    with urllib.request.urlopen(origin+"/api/meta?progress=1", timeout=5) as response:
                        meta = json.load(response)["scan"]
                    if meta["error"] or meta["paused"] or not meta["running"]:
                        raise RuntimeError(f"勘测中断：{meta}")
                    if meta.get("timing"):
                        report["timing"] = meta["timing"]
                    return time.monotonic(), meta["planets"], meta["systems"]
                try:
                    if args.foreground_game:
                        import ctypes
                        user32 = ctypes.WinDLL("user32")
                        user32.GetForegroundWindow.restype = ctypes.c_void_p
                        user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
                        page.evaluate("window.stellarryDesktop.minimizeToTray()", await_promise=True)
                        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                                        f"(New-Object -ComObject WScript.Shell).AppActivate({args.game_pid})"],
                                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=8, check=True)
                    start, planets, systems = sample()
                    samples = report["speed_samples"] = []
                    for seconds in range(10, args.speed_seconds + 1, 10):
                        foreground = []
                        while (remaining := start+seconds-time.monotonic()) > 0:
                            time.sleep(min(1, remaining) if args.foreground_game else remaining)
                            if args.foreground_game:
                                pid = ctypes.c_ulong()
                                user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
                                foreground.append(pid.value == args.game_pid)
                        now, count, total = sample()
                        samples.append(dict(seconds=round(now-start,3), planets=count-planets,
                                            systems=total-systems, rate=round((count-planets)/(now-start),3)))
                        if args.foreground_game:
                            samples[-1]["game_focus"] = [sum(foreground), len(foreground)]
                        try:
                            samples[-1]["ui_systems"] = page.evaluate(
                                "Number(document.querySelector('#systems').textContent)", timeout=3)
                        except TimeoutError:
                            samples[-1]["ui_systems"] = None
                        with output.with_suffix(".jsonl").open("a", encoding="utf-8") as log:
                            print(json.dumps(samples[-1]), file=log)
                        print(samples[-1], report.get("timing", {}), flush=True)
                    check["speed_window"] = now-start >= args.speed_seconds and count>planets
                    if args.speed_seconds >= 300:
                        check["minimum_throughput"] = (count-planets) >= 20 * (now-start)
                    check["ui_responsive"] = all(s["ui_systems"] is not None for s in samples)
                    if not check["ui_responsive"]:
                        raise RuntimeError("勘测速率已记录，界面响应检测超时")
                    if args.foreground_game:
                        page.evaluate("window.__TAURI__.core.invoke('desktop_action',{action:'restoreFromTray'})", await_promise=True)
                except Exception:
                    with urllib.request.urlopen(origin+"/api/scan/stop", data=b"{}", timeout=35):
                        pass
                    raise
            else:
                time.sleep(18)
            page.evaluate("document.querySelector('#pause').click()")
            wait_async(page, "api('/api/meta').then(x=>x.scan.paused)")
            check["pause"] = True
            page.evaluate("refresh(false)", await_promise=True)
            page.wait_for("document.querySelector('#pause').textContent.includes('继续')")
            page.evaluate("document.querySelector('#pause').click()")
            wait_async(page, "api('/api/meta').then(x=>!x.scan.paused)")
            check["resume"] = True
            time.sleep(5)
            page.evaluate("document.querySelector('#stop').click()")
            wait_async(page, "api('/api/meta').then(x=>!x.scan.running&&!x.scan.finishing)")
            snapshot = page.evaluate("api('/api/meta')", await_promise=True)
            report["scan"] = snapshot["scan"]
            check["stop"] = not snapshot["scan"].get("error")
            page.evaluate("refresh(false,true)", await_promise=True)
            check["archive_rows"] = page.evaluate("results.length>0&&document.querySelectorAll('#resultRows tr').length>0")
            if check["archive_rows"]:
                check["archive_planet_upload_field"] = page.evaluate("results.every(row=>'planet_upload_status' in row.generation)")
                if args.preview_record:
                    target = json.dumps(args.preview_record.upper())
                    page.wait_for(f"results.some(row=>row.portal==={target})", timeout=15)
                    page.evaluate(f"selectResult({target})", await_promise=True)
                    check["requested_record"] = page.evaluate(f"currentDetailRow?.portal==={target}")
                else:
                    page.evaluate("selectResult(results[0].portal)", await_promise=True)
                check["upload_button_before_full"] = page.evaluate("document.querySelector('#calibrateUploadStatus').nextElementSibling?.id==='generateFullDetail'")
                report["preview_target"] = page.evaluate("""(()=>{
                    const button=document.querySelector('#generateFullDetail');
                    const target={portal:currentDetailRow.portal,disabled:button.disabled,running:lastScanRunning};
                    button.click();
                    return {...target,started:previewLoading};
                })()""")
                page.wait_for("!previewLoading", timeout=180)
                report["preview_result"] = page.evaluate("""({portal:currentDetailRow?.portal,
                    preview:currentDetailPreview,toast:document.querySelector('#toast').textContent})""")
                check["preview_target_matches"] = (
                    report["preview_target"]["started"] and report["preview_result"]["preview"]
                    and report["preview_result"]["portal"] == report["preview_target"]["portal"]
                )
                check["full_preview"] = page.evaluate("!!currentDetailRow.generation.full_detail_contract")
        if args.jump:
            if args.save_slot is None:
                raise RuntimeError("Live jump requires the user's confirmed --save-slot")
            from Stellarry_GNAT.integrations.restore_point_service import discover_active_save_directory
            save_directory = discover_active_save_directory()
            if save_directory is None:
                raise RuntimeError("Current Steam save directory unavailable")
            page.evaluate("document.querySelector('#settingsButton').click();showSettingsTab('game')")
            page.evaluate(f"document.querySelector('#saveDirectory').value={json.dumps(str(save_directory))};loadSaveSlots()", await_promise=True)
            page.evaluate(f"document.querySelector('#saveSlotSelect').value='{args.save_slot}';document.querySelector('#saveSettings').click()")
            wait_async(page, f"api('/api/meta').then(x=>x.settings.save_slot==={args.save_slot})")
            check["restore_calibration"] = bool(features["restore_reload"]["available"] if args.use_verified_session
                                                else calibration["result"]["capabilities"].get("restore_reload"))
            if not check["restore_calibration"]:
                raise RuntimeError("恢复点入口校准未通过")
            page.evaluate(f"document.querySelector('#galaxy').value='1';document.querySelector('#coordinateInput').value={json.dumps(args.jump_portal)};document.querySelector('#coordinateSearchForm').requestSubmit()")
            page.wait_for(f"!previewLoading&&currentDetailRow?.portal==={json.dumps(args.jump_portal)}&&!document.querySelector('#jumpSelected').disabled", timeout=90)
            page.evaluate("document.querySelector('#jumpSelected').click()")
            page.wait_for("!document.querySelector('#jumpSelected').disabled", timeout=300)
            outcome = page.evaluate("({state:document.querySelector('#jumpSelected').dataset.state,text:document.querySelector('#toast')?.textContent,portal:currentDetailRow?.portal})")
            report["jump"] = outcome
            check["jump_submission"] = outcome.get("state") == "ok"
        for panel in pages[1:]:
            panel.evaluate("setTimeout(()=>window.stellarryDesktop.closeWindow(),100);true")
        page.evaluate("window.stellarryDesktop.quitApplication()")
        process.wait(timeout=60)
        check["clean_exit"] = process.returncode == 0
        assert all(check.values()), report
        report["ok"] = True
    except Exception as error:
        report["ok"] = False
        report["error"] = str(error)
        raise
    finally:
        for page in pages:
            try:
                page.close()
            except Exception:
                pass
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()

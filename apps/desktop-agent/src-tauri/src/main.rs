#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod agent;
mod commands;
mod credentials;
mod execution;
mod spool;

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager, WindowEvent,
};

fn main() {
    let args = std::env::args().collect::<Vec<_>>();
    if args.iter().any(|arg| arg == "--watchdog") {
        run_watchdog();
        return;
    }
    if args.iter().any(|arg| arg == "--watchdog-child") {
        run_application();
        return;
    }
    if !cfg!(debug_assertions) {
        if let Ok(executable) = std::env::current_exe() {
            let _ = std::process::Command::new(executable)
                .arg("--watchdog")
                .spawn();
            return;
        }
    }
    run_application();
}

fn run_watchdog() {
    let Ok(executable) = std::env::current_exe() else {
        return;
    };
    loop {
        let child = std::process::Command::new(&executable)
            .arg("--watchdog-child")
            .spawn();
        match child {
            Ok(mut child) => match child.wait() {
                Ok(status) if status.success() => return,
                _ => std::thread::sleep(std::time::Duration::from_secs(3)),
            },
            Err(_) => std::thread::sleep(std::time::Duration::from_secs(5)),
        }
    }
}

fn run_application() {
    tauri::Builder::default()
        .manage(agent::AgentState::default())
        .setup(|app| {
            app.state::<agent::AgentState>()
                .initialize(app.handle().clone());
            let open = MenuItem::with_id(app, "open", "打开 RPA Agent", true, None::<&str>)?;
            let receive = MenuItem::with_id(app, "receive", "暂停/恢复领取", true, None::<&str>)?;
            let logs = MenuItem::with_id(app, "logs", "打开日志目录", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出 Agent", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &receive, &logs, &quit])?;
            let icon = app.default_window_icon().cloned().expect("default icon");
            TrayIconBuilder::new()
                .icon(icon)
                .menu(&menu)
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "open" => {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                    "receive" => {
                        let state = app.state::<agent::AgentState>();
                        if let Ok(mut status) = state.status.lock() {
                            status.receive_enabled = !status.receive_enabled;
                        };
                    }
                    "logs" => {
                        let _ = commands::open_logs_directory();
                    }
                    "quit" => {
                        let state = app.state::<agent::AgentState>();
                        let busy = state
                            .status
                            .lock()
                            .map(|s| s.current_execution.is_some())
                            .unwrap_or(true);
                        if !busy {
                            app.exit(0);
                        }
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        if let Some(window) = tray.app_handle().get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                })
                .build(app)?;
            if let Some(window) = app.get_webview_window("main") {
                if let Some(icon) = app.default_window_icon() {
                    let _ = window.set_icon(icon.clone());
                }
                #[cfg(windows)]
                if let Err(error) = set_native_window_icons(&window) {
                    eprintln!("Failed to set Windows taskbar/window icons: {error}");
                }
                let app_handle = app.handle().clone();
                window.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        if let Some(window) = app_handle.get_webview_window("main") {
                            let _ = window.hide();
                        }
                    }
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_agent_status,
            commands::get_agent_history,
            commands::get_execution_logs,
            commands::bind_agent,
            commands::set_receive_enabled,
            commands::set_autostart_enabled,
            commands::open_logs_directory,
            commands::clean_idle_cache,
            commands::check_for_updates,
            commands::cancel_execution,
        ])
        .run(tauri::generate_context!())
        .expect("failed to run RPA Agent");
}

#[cfg(windows)]
fn set_native_window_icons(window: &tauri::WebviewWindow) -> Result<(), String> {
    use std::{
        fs,
        os::windows::ffi::OsStrExt,
        sync::{Mutex, OnceLock},
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        LoadImageW, SendMessageW, ICON_BIG, ICON_SMALL, IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON,
    };

    static ICON_HANDLES: OnceLock<Mutex<Vec<usize>>> = OnceLock::new();
    let icon_path = dirs::data_local_dir()
        .ok_or("AGENT_USER_DATA_DIRECTORY_UNAVAILABLE")?
        .join("RpaAgent")
        .join("icons")
        .join("rpa-agent.ico");
    let parent = icon_path
        .parent()
        .ok_or("AGENT_ICON_DIRECTORY_UNAVAILABLE")?;
    fs::create_dir_all(parent).map_err(|_| "AGENT_ICON_DIRECTORY_UNAVAILABLE")?;
    fs::write(&icon_path, include_bytes!("../icons/icon.ico"))
        .map_err(|_| "AGENT_ICON_WRITE_FAILED")?;
    let path: Vec<u16> = icon_path.as_os_str().encode_wide().chain(Some(0)).collect();
    let hwnd = window.hwnd().map_err(|_| "WINDOW_HANDLE_UNAVAILABLE")?.0;
    let mut handles = ICON_HANDLES
        .get_or_init(|| Mutex::new(Vec::new()))
        .lock()
        .map_err(|_| "WINDOW_ICON_STATE_UNAVAILABLE")?;
    for (size, icon_type) in [(32, ICON_BIG), (16, ICON_SMALL)] {
        let icon = unsafe {
            LoadImageW(
                std::ptr::null_mut(),
                path.as_ptr(),
                IMAGE_ICON,
                size,
                size,
                LR_LOADFROMFILE,
            )
        };
        if icon.is_null() {
            return Err("WINDOW_ICON_LOAD_FAILED".into());
        }
        unsafe {
            SendMessageW(hwnd, WM_SETICON, icon_type as usize, icon as isize);
        }
        handles.push(icon as usize);
    }
    Ok(())
}

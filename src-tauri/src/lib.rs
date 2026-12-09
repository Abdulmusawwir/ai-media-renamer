//! Tauri desktop shell for AI Media Renamer.

mod backend;
mod commands;
mod settings;
mod tray;

use std::error::Error;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use backend::BackendProcess;
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, RunEvent, WebviewUrl,
    WebviewWindow, WebviewWindowBuilder,
};

/// Shared shell state consumed by the command bridge and later lifecycle tasks.
#[derive(Default)]
pub struct ShellState {
    pub backend: Mutex<Option<BackendProcess>>,
    pub port: Mutex<Option<u16>>,
    pub token: Mutex<Option<String>>,
    pub pending_paths: Mutex<Vec<PathBuf>>,
    pub ready: AtomicBool,
    pub failed: AtomicBool,
    pub startup_error: Mutex<Option<String>>,
    pub quitting: AtomicBool,
    pub data_dir: Mutex<Option<PathBuf>>,
    /// Throttles geometry writes while the user drags the window.
    pub geometry_saved_at: Mutex<Option<Instant>>,
}

/// Build and run the desktop shell.
pub fn run() {
    let app = tauri::Builder::default()
        // Single-instance must be registered before every other plugin.
        .plugin(tauri_plugin_single_instance::init(|app, argv, cwd| {
            handle_second_instance(app, argv, cwd);
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(ShellState::default())
        .invoke_handler(tauri::generate_handler![
            commands::desktop_ready,
            commands::pending_paths,
            commands::release_page_url,
            commands::get_shell_settings,
            commands::set_close_to_tray,
            commands::open_logs,
            commands::open_data_folder,
            commands::get_backend_status,
            commands::restart_app,
            commands::run_setup,
            commands::close_setup,
            commands::startup_error,
            commands::retry_startup,
            commands::quit_app
        ])
        .on_window_event(|window, event| {
            // Only the main window honours close-to-tray; the setup window
            // closes normally.
            if window.label() != "main" {
                return;
            }
            // Geometry persistence: throttled writes while dragging, and a
            // forced write when the window closes/hides/is destroyed so the
            // last resting position is what the next launch restores.
            if matches!(
                event,
                tauri::WindowEvent::Resized(_) | tauri::WindowEvent::Moved(_)
            ) {
                maybe_save_window_geometry(window);
            } else if matches!(
                event,
                tauri::WindowEvent::Destroyed | tauri::WindowEvent::Focused(false)
            ) {
                save_window_geometry(window);
            }
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                save_window_geometry(window);
                let app = window.app_handle();
                let state = app.state::<ShellState>();
                if state.quitting.load(Ordering::SeqCst) {
                    return;
                }
                if crate::settings::load_shell_settings(app).close_to_tray {
                    // Hide silently: a modal dialog here is confusing when the
                    // wizard or a restart closes the window as part of its own
                    // flow. The tray icon and its "Show" item are the cue.
                    api.prevent_close();
                    let _ = window.hide();
                    settings::log("window closed; app remains in the system tray");
                }
            }
        })
        .setup(|app| {
            setup(app)?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build the AI Media Renamer desktop shell");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            stop_backend(app_handle);
        }
    });
}

fn setup(app: &mut tauri::App) -> Result<(), Box<dyn Error>> {
    let handle = app.handle().clone();
    let data_dir = backend::resolve_data_dir();
    std::fs::create_dir_all(settings::logs_dir(&data_dir))?;

    // The backend and the setup child must resolve the same data root.
    std::env::set_var("AMR_DATA_DIR", &data_dir);
    if let Err(err) = settings::init_logging(&data_dir) {
        settings::log(&format!("could not initialise the shell log: {err}"));
    }

    settings::log(&format!(
        "shell starting: version {}, data root {}",
        env!("CARGO_PKG_VERSION"),
        data_dir.display()
    ));

    {
        let state = handle.state::<ShellState>();
        let mut stored = state
            .data_dir
            .lock()
            .map_err(|_| std::io::Error::other("shell state lock poisoned"))?;
        *stored = Some(data_dir.clone());
    }

    tray::build_tray(&handle)?;

    if cfg!(debug_assertions) {
        settings::log("debug build: backend is not spawned; loading the Vite dev server");
        let window = create_main_window(&handle, None, None)?;
        window.show()?;
        window.set_focus()?;
        return Ok(());
    }

    // Startup runs off the main thread so the event loop keeps dispatching
    // while the backend boots. The main window appears as soon as it is ready;
    // there is no separate splash window to keep in sync.
    start_release(&handle);
    Ok(())
}

pub(crate) fn start_release(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        stop_backend(&app);
        match start_backend(&app) {
            Ok(()) => finish_startup(app),
            Err(err) => {
                settings::log(&format!("backend startup failed: {err}"));
                prompt_failure(app, err);
            }
        }
    });
}

fn finish_startup(app: AppHandle) {
    let (port, token) = match read_connection(&app) {
        Ok(connection) => connection,
        Err(err) => {
            prompt_failure(app, err);
            return;
        }
    };

    // Window creation is marshalled to the main thread by Tauri; doing it from
    // this worker avoids the WebView2 deadlock that hits synchronous event
    // handlers on Windows.
    match create_main_window(&app, Some(port), Some(&token)) {
        Ok(window) => {
            // Show immediately: the backend is already ready at this point,
            // so there is no reason to sit hidden in the tray until the SPA
            // asks via desktop_ready (which still navigates/focuses).
            let _ = window.show();
            let _ = window.set_focus();
            spawn_ready_fallback(app)
        }
        Err(err) => {
            let message = format!("could not create the main window: {err}");
            settings::log(&message);
            prompt_failure(app, message);
        }
    }
}

fn handle_second_instance(app: &AppHandle, argv: Vec<String>, cwd: String) {
    let cwd = PathBuf::from(cwd);
    let mut candidates = Vec::new();
    for argument in argv.into_iter().skip(1) {
        let path = PathBuf::from(&argument);
        let absolute = if path.is_absolute() {
            path
        } else {
            cwd.join(path)
        };
        if let Some(value) = absolute.to_str() {
            candidates.push(value.to_string());
        }
    }

    let paths = backend::filter_path_args(&candidates);
    if !paths.is_empty() {
        let state = app.state::<ShellState>();
        if let Ok(mut pending) = state.pending_paths.lock() {
            pending.extend(paths.clone());
        };
    }

    focus_main(app);

    if !paths.is_empty() && app.get_webview_window("main").is_some() {
        let payload: Vec<String> = paths
            .iter()
            .map(|path| path.to_string_lossy().into_owned())
            .collect();
        let _ = app.emit("desktop://open-paths", payload);
    }
}

fn focus_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn start_backend(app: &AppHandle) -> Result<(), String> {
    let mut last_error = String::from("backend did not start");

    for _ in 0..3 {
        let port = backend::pick_port().map_err(|err| format!("could not pick a port: {err}"))?;
        let token = backend::generate_token();
        settings::log(&format!("spawning backend on 127.0.0.1:{port}"));

        let mut process = match backend::spawn_backend(port, &token) {
            Ok(process) => process,
            Err(err) => {
                last_error = err;
                continue;
            }
        };

        match backend::wait_for_health(port, Duration::from_secs(30)) {
            Ok(health) => {
                let shell_version = env!("CARGO_PKG_VERSION");
                if !backend::version_compatible(
                    shell_version,
                    &health.version,
                    cfg!(debug_assertions),
                ) {
                    let _ = process.stop();
                    return Err(format!(
                        "backend version {} does not match shell version {}; reinstall the app",
                        health.version, shell_version
                    ));
                }
                if health.version != shell_version {
                    settings::log(&format!(
                        "version mismatch: shell {}, backend {}; continuing in debug",
                        shell_version, health.version
                    ));
                }

                {
                    let state = app.state::<ShellState>();
                    *state
                        .port
                        .lock()
                        .map_err(|_| "shell state lock poisoned".to_string())? = Some(port);
                    *state
                        .token
                        .lock()
                        .map_err(|_| "shell state lock poisoned".to_string())? = Some(token);
                    *state
                        .backend
                        .lock()
                        .map_err(|_| "shell state lock poisoned".to_string())? = Some(process);
                }

                settings::log(&format!("backend ready: version {}", health.version));
                return Ok(());
            }
            Err(err) => {
                last_error = err;
                let _ = process.stop();
            }
        }
    }

    Err(last_error)
}

fn read_connection(app: &AppHandle) -> Result<(u16, String), String> {
    let state = app.state::<ShellState>();
    let port = *state
        .port
        .lock()
        .map_err(|_| "shell state lock poisoned".to_string())?
        .as_ref()
        .ok_or_else(|| "backend port is not set".to_string())?;
    let token = state
        .token
        .lock()
        .map_err(|_| "shell state lock poisoned".to_string())?
        .clone()
        .ok_or_else(|| "backend token is not set".to_string())?;
    Ok((port, token))
}

fn create_main_window(
    app: &AppHandle,
    port: Option<u16>,
    token: Option<&str>,
) -> Result<WebviewWindow, Box<dyn Error>> {
    let mut config = app
        .config()
        .app
        .windows
        .iter()
        .find(|window| window.label == "main")
        .cloned()
        .ok_or_else(|| std::io::Error::other("tauri.conf.json has no main window"))?;

    if let Some(port) = port {
        config.url = WebviewUrl::External(format!("http://127.0.0.1:{port}").parse()?);
    } else if let Some(dev_url) = app.config().build.dev_url.clone() {
        config.url = WebviewUrl::External(dev_url);
    }

    let mut builder = WebviewWindowBuilder::from_config(app, &config)?;
    if let Some(token) = token {
        let port = port.ok_or_else(|| std::io::Error::other("backend port is not set"))?;
        let script = desktop_init_script(port, token);
        builder = builder.initialization_script(script.as_str());
    }

    let window = builder.build()?;
    apply_saved_geometry(&window);
    Ok(window)
}

/// Restore the main window's last size/position/maximized state. The window
/// is created hidden (`visible: false`), so this lands before first show.
/// Invalid saved values are ignored (config defaults apply).
fn apply_saved_geometry(window: &WebviewWindow) {
    let settings = settings::load_shell_settings(window.app_handle());
    let Some(geometry) = settings.window.filter(|geometry| geometry.is_sane()) else {
        return;
    };
    // `set_size` sets the inner (client) size, so it round-trips with the
    // `inner_size` captured in save_window_geometry.
    let _ = window.set_size(PhysicalSize::new(geometry.width, geometry.height));
    if let (Some(x), Some(y)) = (geometry.x, geometry.y) {
        let _ = window.set_position(PhysicalPosition::new(x, y));
    }
    if geometry.maximized {
        let _ = window.maximize();
    }
}

/// Persist the main window's current geometry into `desktop.json`,
/// preserving the other shell settings.
fn save_window_geometry(window: &tauri::Window) {
    let (Ok(size), Ok(position)) = (window.inner_size(), window.outer_position()) else {
        return;
    };
    let mut settings = settings::load_shell_settings(window.app_handle());
    settings.window = Some(settings::WindowGeometry {
        width: size.width,
        height: size.height,
        x: Some(position.x),
        y: Some(position.y),
        maximized: window.is_maximized().unwrap_or(false),
    });
    if let Err(err) = settings::save_shell_settings(window.app_handle(), &settings) {
        settings::log(&format!("could not save window geometry: {err}"));
    }
    if let Ok(mut slot) = window
        .app_handle()
        .state::<ShellState>()
        .geometry_saved_at
        .lock()
    {
        *slot = Some(Instant::now());
    }
}

/// Write geometry at most once every two seconds (drag events fire rapidly);
/// close/hide/destroy force a final write via `save_window_geometry`.
fn maybe_save_window_geometry(window: &tauri::Window) {
    let state = window.app_handle().state::<ShellState>();
    let now = Instant::now();
    if let Ok(mut slot) = state.geometry_saved_at.lock() {
        if slot.is_some_and(|saved| now.duration_since(saved) < Duration::from_secs(2)) {
            return;
        }
        *slot = Some(now);
    }
    save_window_geometry(window);
}

pub(crate) fn open_setup_window(app: &AppHandle) -> Result<(), Box<dyn Error>> {
    let (port, token) = {
        let state = app.state::<ShellState>();
        let port = *state
            .port
            .lock()
            .map_err(|_| std::io::Error::other("shell state lock poisoned"))?;
        let token = state
            .token
            .lock()
            .map_err(|_| std::io::Error::other("shell state lock poisoned"))?
            .clone()
            .unwrap_or_default();
        (
            port.ok_or_else(|| std::io::Error::other("backend port is not set"))?,
            token,
        )
    };
    let target = format!("http://127.0.0.1:{port}/setup");
    if let Some(window) = app.get_webview_window("setup") {
        window.navigate(target.parse()?)?;
        window.show()?;
        window.set_focus()?;
        return Ok(());
    }
    // Mirror create_main_window: build from the tauri.conf window config with
    // the backend URL, instead of WebviewWindowBuilder::new with an external
    // URL (which stayed about:blank in installed testing).
    let mut config = app
        .config()
        .app
        .windows
        .iter()
        .find(|window| window.label == "setup")
        .cloned()
        .ok_or_else(|| std::io::Error::other("tauri.conf.json has no setup window"))?;
    config.url = WebviewUrl::External(target.parse()?);
    let script = desktop_init_script(port, &token);
    let _window = WebviewWindowBuilder::from_config(app, &config)?
        .initialization_script(script.as_str())
        .build()?;
    settings::log("setup window created; navigating after webview is ready");
    // External windows do not navigate on build alone, and a navigate issued
    // immediately after build can be dropped before the webview is ready
    // (the main window avoids this by navigating from desktop_ready, seconds
    // later). Delay briefly, then navigate on the main thread.
    let app_for_nav = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(700));
        let nav_app = app_for_nav.clone();
        let _ = app_for_nav.run_on_main_thread(move || {
            if let Some(window) = nav_app.get_webview_window("setup") {
                if let Ok(url) = target.parse() {
                    match window.navigate(url) {
                        Ok(()) => settings::log("setup window navigation requested"),
                        Err(err) => {
                            settings::log(&format!("setup window navigation failed: {err}"))
                        }
                    }
                }
                let _ = window.show();
                let _ = window.set_focus();
            }
        });
    });
    Ok(())
}

fn desktop_init_script(port: u16, token: &str) -> String {
    let token = serde_json::to_string(token).unwrap_or_else(|_| "\"\"".to_string());
    let version =
        serde_json::to_string(env!("CARGO_PKG_VERSION")).unwrap_or_else(|_| "\"\"".to_string());
    format!(
        r#"
        (() => {{
          const expected = "http://127.0.0.1:{port}";
          if (window.location.origin !== expected) return;
          window.__AMR_DESKTOP__ = true;
          window.__AMR_DESKTOP_TOKEN__ = {token};
          window.__AMR_DESKTOP_PORT__ = {port};
          window.__AMR_DESKTOP_VERSION__ = {version};
        }})();
        "#
    )
}

fn spawn_ready_fallback(app: AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(10));

        let state = app.state::<ShellState>();
        if state.ready.load(Ordering::SeqCst) || state.failed.load(Ordering::SeqCst) {
            return;
        }

        settings::log("desktop_ready was not received within 10s; showing the main window");
        if let Some(window) = app.get_webview_window("main") {
            let _ = window.show();
            let _ = window.set_focus();
        }
    });
}

fn prompt_failure(app: AppHandle, error: String) {
    {
        let state = app.state::<ShellState>();
        if let Ok(mut slot) = state.startup_error.lock() {
            *slot = Some(error.clone());
        };
    }
    settings::log(&format!("backend startup failed: {error}"));
    let for_thread = app.clone();
    std::thread::spawn(move || {
        if let Err(err) = crate::open_startup_error_window(&for_thread) {
            settings::log(&format!("could not open startup error window: {err}"));
        }
    });
}

/// Show the in-app startup error page (embedded SPA) instead of a native
/// dialog, so startup failures match the app UI. The page reads the stored
/// message via the `startup_error` command and offers Retry / Open Logs /
/// Quit through the same commands.
pub(crate) fn open_startup_error_window(app: &AppHandle) -> Result<(), Box<dyn Error>> {
    if let Some(window) = app.get_webview_window("startup-error") {
        window.reload()?;
        window.show()?;
        window.set_focus()?;
        return Ok(());
    }
    let mut config = app
        .config()
        .app
        .windows
        .iter()
        .find(|window| window.label == "startup-error")
        .cloned()
        .ok_or_else(|| std::io::Error::other("tauri.conf.json has no startup-error window"))?;
    config.url = WebviewUrl::App("index.html".into());
    let window = WebviewWindowBuilder::from_config(app, &config)?
        .initialization_script("window.__AMR_STARTUP_ERROR__ = true;")
        .build()?;
    window.show()?;
    window.set_focus()?;
    Ok(())
}

pub fn stop_backend(app: &AppHandle) {
    let state = app.state::<ShellState>();
    let mut backend = state
        .backend
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());

    if let Some(mut process) = backend.take() {
        settings::log("stopping backend");
        if let Err(err) = process.stop() {
            settings::log(&format!("backend stop failed: {err}"));
        }
    }
}

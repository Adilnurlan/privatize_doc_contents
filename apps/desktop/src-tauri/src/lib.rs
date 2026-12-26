//! The desktop application: a window over the privacy engine's local API.
//!
//! The engine runs as a child process (see `engine.rs`). The window asks for the API's
//! address and token with `engine_connection` and talks to the API directly; the
//! content security policy lets it reach only 127.0.0.1 on the engine's port.
//!
//! The only plugin is the native file dialog, for choosing documents, where to save
//! the anonymized copy and a model pack; the window may open those two dialogs, set its
//! frame's theme and nothing else (capabilities/default.json). The chosen paths go to the engine, whose
//! own path policy decides what it may read and write; a model pack goes to the
//! engine's installer, which installs only this release's files.

mod engine;

use std::path::Path;

use engine::{Connection, Engine};
use tauri::{Manager, RunEvent, State};

/// The API's base URL and token. Blocking (it waits for the engine's token), so it runs
/// off the main thread.
#[tauri::command(async)]
fn engine_connection(engine: State<'_, Engine>) -> Result<Connection, String> {
    engine.connection()
}

/// Install a model pack (ADR 0027), then restart the engine. Blocking, off the main
/// thread. The answer, or the error, is the installer's last line.
#[tauri::command(async)]
fn install_models(engine: State<'_, Engine>, path: String) -> Result<String, String> {
    engine.install_models(Path::new(&path))
}

/// `null` while the started engine runs (or none was started); its exit code once it
/// stopped (`-1` when it was killed by a signal).
#[tauri::command]
fn engine_exit_code(engine: State<'_, Engine>) -> Option<i32> {
    engine.exit_code().map(|code| code.unwrap_or(-1))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            // The packaged engine is in the application's resources (a release build).
            app.manage(Engine::new(app.path().resource_dir().ok()));
            app.state::<Engine>().start();
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            engine_connection,
            engine_exit_code,
            install_models
        ])
        .build(tauri::generate_context!())
        .expect("error while building the application");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<Engine>().stop();
        }
    });
}

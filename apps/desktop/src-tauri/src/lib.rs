//! The desktop application: a window over the privacy engine's local API.
//!
//! The engine runs as a child process (see `engine.rs`). The window asks for the API's
//! address and token with `engine_connection` and talks to the API directly; the
//! content security policy lets it reach only 127.0.0.1 on the engine's port.
//!
//! The only plugin is the native file dialog, for choosing documents and where to save
//! the anonymized copy; the window may open those two dialogs and nothing else
//! (capabilities/default.json). The chosen paths go to the engine, whose own path
//! policy decides what it may read and write.

mod engine;

use engine::{Connection, Engine};
use tauri::{Manager, RunEvent, State};

/// The API's base URL and token. Blocking (it waits for the engine's token), so it runs
/// off the main thread.
#[tauri::command(async)]
fn engine_connection(engine: State<'_, Engine>) -> Result<Connection, String> {
    engine.connection()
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
        .manage(Engine::new())
        .setup(|app| {
            app.state::<Engine>().start();
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            engine_connection,
            engine_exit_code
        ])
        .build(tauri::generate_context!())
        .expect("error while building the application");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<Engine>().stop();
        }
    });
}

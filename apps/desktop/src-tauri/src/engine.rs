//! The privacy engine as a child process of the application.
//!
//! The application starts `privacy-engine serve` from the project's virtual environment
//! (Phase 3; a packaged engine is Phase 5), holds the child's standard input open, and
//! closes it on exit: the engine stops when its stdin closes, also when the application
//! crashed. The engine creates the per-install token; the application reads it from the
//! engine's data folder and hands it to its own window only.
//!
//! Nothing here goes over the network: the engine listens on 127.0.0.1 only, and the
//! virtual environment is used as it is (no `uv run`, which may sync packages).

use std::env;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

pub const PORT: u16 = 8765;
/// The origin of the Vite development server, allowed by the engine in debug builds.
pub const DEV_ORIGIN: &str = "http://localhost:1420";
const TOKEN_FILE: &str = "api-token";
const TOKEN_WAIT: Duration = Duration::from_secs(30);
const STOP_WAIT: Duration = Duration::from_secs(5);

/// Where the engine keeps its per-user files: the same rule as `engine/paths.py`.
pub fn app_data_dir() -> Option<PathBuf> {
    if let Some(configured) = env::var_os("PRIVACY_ENGINE_HOME").filter(|v| !v.is_empty()) {
        return Some(PathBuf::from(configured));
    }
    let home = env::var_os("HOME").map(PathBuf::from);
    if cfg!(target_os = "macos") {
        return home.map(|h| h.join("Library/Application Support/privacy-engine"));
    }
    if cfg!(target_os = "windows") {
        return env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .or(home)
            .map(|b| b.join("privacy-engine"));
    }
    env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home.map(|h| h.join(".local/share")))
        .map(|b| b.join("privacy-engine"))
}

/// The project folder: `PRIVACY_ENGINE_PROJECT`, or the repository this crate is in.
pub fn project_dir() -> PathBuf {
    if let Some(configured) = env::var_os("PRIVACY_ENGINE_PROJECT").filter(|v| !v.is_empty()) {
        return PathBuf::from(configured);
    }
    // apps/desktop/src-tauri -> the repository root
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..")
}

/// The `privacy-engine` entry point of the project's virtual environment.
pub fn engine_executable(project: &Path) -> PathBuf {
    if cfg!(target_os = "windows") {
        project.join(".venv").join("Scripts").join("privacy-engine.exe")
    } else {
        project.join(".venv").join("bin").join("privacy-engine")
    }
}

pub fn serve_args(port: u16, dev: bool) -> Vec<String> {
    let mut args = vec![
        "serve".to_string(),
        "--port".to_string(),
        port.to_string(),
        "--exit-with-stdin".to_string(),
    ];
    if dev {
        args.push("--allow-origin".to_string());
        args.push(DEV_ORIGIN.to_string());
    }
    args
}

/// The token, once the engine has written it. A token file others can read is refused,
/// as the engine itself refuses it.
pub fn read_token(path: &Path) -> io::Result<String> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let meta = fs::symlink_metadata(path)?;
        if !meta.file_type().is_file() {
            return Err(io::Error::other("the token file is not a regular file"));
        }
        if meta.mode() & 0o077 != 0 {
            return Err(io::Error::other("the token file is readable by others"));
        }
    }
    let token = fs::read_to_string(path)?.trim().to_string();
    if token.len() < 32 {
        return Err(io::Error::other("the token file is empty or damaged"));
    }
    Ok(token)
}

#[derive(Default)]
struct Running {
    child: Option<Child>,
    stdin: Option<ChildStdin>,
}

/// The engine process and what the window needs to talk to it.
pub struct Engine {
    running: Mutex<Running>,
    start_error: Mutex<Option<String>>,
}

#[derive(serde::Serialize)]
pub struct Connection {
    pub base_url: String,
    pub token: String,
}

impl Engine {
    pub fn new() -> Self {
        Self { running: Mutex::new(Running::default()), start_error: Mutex::new(None) }
    }

    /// Start the engine. When the port is taken (an engine the user started himself with
    /// `privacy-engine serve`), the child exits and the window still finds that engine
    /// with the same token.
    pub fn start(&self) {
        let project = project_dir();
        let executable = engine_executable(&project);
        if !executable.exists() {
            self.fail(
                "The engine is not installed in the project: run `uv sync` in the project \
                 folder, then start the application again.",
            );
            return;
        }
        let spawned = Command::new(&executable)
            .args(serve_args(PORT, cfg!(debug_assertions)))
            .current_dir(&project)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::inherit())
            .spawn();
        match spawned {
            Ok(mut child) => {
                let stdin = child.stdin.take();
                let mut running = self.running.lock().expect("engine state");
                running.child = Some(child);
                running.stdin = stdin;
            }
            Err(error) => self.fail(&format!("The engine could not be started: {error}.")),
        }
    }

    fn fail(&self, message: &str) {
        *self.start_error.lock().expect("engine state") = Some(message.to_string());
    }

    /// The base URL and the token; waits for the engine to write the token.
    pub fn connection(&self) -> Result<Connection, String> {
        if let Some(error) = self.start_error.lock().expect("engine state").clone() {
            return Err(error);
        }
        let path = app_data_dir()
            .ok_or("The engine's data folder is unknown.")?
            .join(TOKEN_FILE);
        let deadline = Instant::now() + TOKEN_WAIT;
        loop {
            match read_token(&path) {
                Ok(token) => {
                    return Ok(Connection {
                        base_url: format!("http://127.0.0.1:{PORT}/api/v1"),
                        token,
                    });
                }
                Err(error) if error.kind() == io::ErrorKind::NotFound => {
                    if Instant::now() >= deadline {
                        return Err("The engine did not start in time.".to_string());
                    }
                    thread::sleep(Duration::from_millis(200));
                }
                Err(error) => return Err(format!("The engine's token cannot be used: {error}.")),
            }
        }
    }

    /// Whether the started engine is still running, and its exit code if it stopped.
    pub fn exit_code(&self) -> Option<Option<i32>> {
        let mut running = self.running.lock().expect("engine state");
        let child = running.child.as_mut()?;
        match child.try_wait() {
            Ok(Some(status)) => Some(status.code()),
            _ => None,
        }
    }

    /// Close the engine's stdin (it stops by itself), then kill it if it does not.
    pub fn stop(&self) {
        let mut running = self.running.lock().expect("engine state");
        running.stdin.take();
        if let Some(mut child) = running.child.take() {
            let deadline = Instant::now() + STOP_WAIT;
            while Instant::now() < deadline {
                if let Ok(Some(_)) = child.try_wait() {
                    return;
                }
                thread::sleep(Duration::from_millis(100));
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl Default for Engine {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn serve_args_listen_on_the_port_and_exit_with_stdin() {
        assert_eq!(serve_args(8765, false), ["serve", "--port", "8765", "--exit-with-stdin"]);
        let dev = serve_args(8765, true);
        assert_eq!(&dev[4..], ["--allow-origin", DEV_ORIGIN]);
    }

    #[test]
    fn the_executable_is_in_the_virtual_environment() {
        let path = engine_executable(Path::new("/p"));
        assert!(path.starts_with("/p/.venv"));
        assert!(path.to_string_lossy().contains("privacy-engine"));
    }

    #[test]
    fn the_project_is_the_repository() {
        let project = project_dir();
        assert!(project.join("pyproject.toml").exists());
        assert!(project.join("engine").join("api").exists());
    }

    #[cfg(unix)]
    #[test]
    fn unsafe_or_short_tokens_are_refused() {
        use std::os::unix::fs::PermissionsExt;
        let dir = env::temp_dir().join(format!("pe-token-test-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join(TOKEN_FILE);
        fs::write(&path, "x".repeat(43)).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        assert_eq!(read_token(&path).unwrap().len(), 43);
        fs::set_permissions(&path, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(read_token(&path).is_err());
        fs::write(&path, "short").unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        assert!(read_token(&path).is_err());
        fs::remove_dir_all(&dir).unwrap();
    }
}

//! The privacy engine as a child process of the application.
//!
//! The application starts `privacy-engine serve` from the project's virtual environment
//! (Phase 3; a packaged engine is Phase 5), holds the child's standard input open, and
//! closes it on exit: the engine stops when its stdin closes, also when the application
//! crashed. The engine makes a new token each time it starts; the application reads it
//! from the engine's data folder and hands it to its own window only.
//!
//! Before that, the engine must prove it holds the token. Another user of the computer
//! can listen on the port while the engine is not running, and a window that sent the
//! token there would give it away. The application asks `GET /api/v1/handshake?nonce=…`
//! (no token needed) and checks the answer: an HMAC-SHA256 of its random nonce keyed with
//! the token (`engine/api/security.py`, `server_proof`).
//!
//! Nothing here goes over the network: the engine listens on 127.0.0.1 only, and the
//! virtual environment is used as it is (no `uv run`, which may sync packages).
//!
//! On macOS the engine runs in the kernel's sandbox (`sandbox-exec`, ADR 0024): it may
//! listen and answer on loopback, and every other network operation is denied, the
//! system's name resolver too. Its in-process guard (`engine/offline.py`) is then the
//! second wall, not the only one.

use std::env;
use std::fs;
use std::io::{self, Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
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
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(5);
const PROOF_CONTEXT: &[u8] = b"privacy-engine handshake v1\n";
/// The longest answer to the handshake that is read.
const MAX_ANSWER: u64 = 4096;

/// macOS's sandbox launcher.
pub const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";
/// The engine's sandbox profile. Kept the same as `ENGINE_PROFILE` in `engine/sandbox.py`
/// (`tests/security/test_offline_os.py` compares them).
pub const ENGINE_PROFILE: &str = concat!(
    "(version 1)(allow default)(deny network*)",
    "(allow network-bind (local ip \"localhost:*\"))",
    "(allow network-inbound (local ip \"localhost:*\"))",
    "(deny mach-lookup (global-name \"com.apple.dnssd.service\"))",
);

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
        project
            .join(".venv")
            .join("Scripts")
            .join("privacy-engine.exe")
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

/// The program to start and its arguments: the engine in its sandbox when `sandbox`
/// (the launcher) is given, else the engine itself.
pub fn engine_command(
    executable: &Path,
    args: Vec<String>,
    sandbox: Option<&Path>,
) -> (PathBuf, Vec<String>) {
    match sandbox {
        Some(launcher) => {
            let mut sandboxed = vec![
                "-p".to_string(),
                ENGINE_PROFILE.to_string(),
                executable.to_string_lossy().into_owned(),
            ];
            sandboxed.extend(args);
            (launcher.to_path_buf(), sandboxed)
        }
        None => (executable.to_path_buf(), args),
    }
}

/// The sandbox launcher, on macOS where it is installed.
fn sandbox_launcher() -> Option<&'static Path> {
    let launcher = Path::new(SANDBOX_EXEC);
    (cfg!(target_os = "macos") && launcher.is_file()).then_some(launcher)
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

/// HMAC-SHA256 (RFC 2104) over the SHA-256 the build already has.
pub fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    use sha2::{Digest, Sha256};
    const BLOCK: usize = 64;
    let mut block = [0u8; BLOCK];
    if key.len() > BLOCK {
        block[..32].copy_from_slice(&Sha256::digest(key));
    } else {
        block[..key.len()].copy_from_slice(key);
    }
    let mut inner = Sha256::new();
    inner.update(block.map(|b| b ^ 0x36));
    inner.update(message);
    let mut outer = Sha256::new();
    outer.update(block.map(|b| b ^ 0x5c));
    outer.update(inner.finalize());
    let mut out = [0u8; 32];
    out.copy_from_slice(&outer.finalize());
    out
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// What the program on the port answered to the handshake.
#[derive(Debug, PartialEq, Eq)]
pub enum Proof {
    /// The engine with this token.
    Valid,
    /// Something answered, without the proof for this token.
    Invalid,
}

/// The proof the engine must give for `nonce`.
pub fn expected_proof(token: &str, nonce: &str) -> String {
    let mut message = PROOF_CONTEXT.to_vec();
    message.extend_from_slice(nonce.as_bytes());
    hex(&hmac_sha256(token.as_bytes(), &message))
}

/// Ask the program on the port to prove it holds `token`. An error: nothing listens, or
/// it did not answer in time.
pub fn handshake(port: u16, token: &str) -> io::Result<Proof> {
    let mut random = [0u8; 32];
    getrandom::fill(&mut random).map_err(|e| io::Error::other(e.to_string()))?;
    let nonce = hex(&random);
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&address, HANDSHAKE_TIMEOUT)?;
    stream.set_read_timeout(Some(HANDSHAKE_TIMEOUT))?;
    stream.set_write_timeout(Some(HANDSHAKE_TIMEOUT))?;
    write!(
        stream,
        "GET /api/v1/handshake?nonce={nonce} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\
         Connection: close\r\n\r\n"
    )?;
    let mut answer = Vec::new();
    stream.take(MAX_ANSWER).read_to_end(&mut answer)?;
    Ok(check_answer(&answer, &expected_proof(token, &nonce)))
}

/// Whether an HTTP answer is a 200 whose JSON body carries `expected` as its proof.
pub fn check_answer(answer: &[u8], expected: &str) -> Proof {
    let text = String::from_utf8_lossy(answer);
    let Some((head, body)) = text.split_once("\r\n\r\n") else {
        return Proof::Invalid;
    };
    let status_ok = head.lines().next().is_some_and(|line| {
        let mut parts = line.split_whitespace();
        parts.next().is_some_and(|v| v.starts_with("HTTP/1.")) && parts.next() == Some("200")
    });
    if !status_ok {
        return Proof::Invalid;
    }
    let proof = serde_json::from_str::<serde_json::Value>(body.trim())
        .ok()
        .and_then(|v| v.get("proof").and_then(|p| p.as_str()).map(str::to_owned));
    match proof {
        Some(proof) if constant_time_eq(proof.as_bytes(), expected.as_bytes()) => Proof::Valid,
        _ => Proof::Invalid,
    }
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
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
        Self {
            running: Mutex::new(Running::default()),
            start_error: Mutex::new(None),
        }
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
        let (program, args) = engine_command(
            &executable,
            serve_args(PORT, cfg!(debug_assertions)),
            sandbox_launcher(),
        );
        let spawned = Command::new(&program)
            .args(args)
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

    /// The base URL and the token, once the engine on the port has proved it holds the
    /// token. Waits for the engine to start and to write its new token.
    pub fn connection(&self) -> Result<Connection, String> {
        if let Some(error) = self.start_error.lock().expect("engine state").clone() {
            return Err(error);
        }
        let path = app_data_dir()
            .ok_or("The engine's data folder is unknown.")?
            .join(TOKEN_FILE);
        let deadline = Instant::now() + TOKEN_WAIT;
        let mut answered_without_proof = false;
        loop {
            match read_token(&path) {
                Ok(token) => match handshake(PORT, &token) {
                    Ok(Proof::Valid) => {
                        return Ok(Connection {
                            base_url: format!("http://127.0.0.1:{PORT}/api/v1"),
                            token,
                        });
                    }
                    // The engine may not have written its new token yet: read it again.
                    Ok(Proof::Invalid) => answered_without_proof = true,
                    Err(_) => answered_without_proof = false, // not listening yet
                },
                Err(error) if error.kind() == io::ErrorKind::NotFound => {}
                Err(error) => return Err(format!("The engine's token cannot be used: {error}.")),
            }
            if Instant::now() >= deadline {
                return Err(if answered_without_proof {
                    format!(
                        "Another program answers on the engine's port {PORT} and cannot prove \
                         it is the engine. Nothing was sent to it. Close that program, or \
                         restart the computer, then open the application again."
                    )
                } else {
                    "The engine did not start in time.".to_string()
                });
            }
            thread::sleep(Duration::from_millis(200));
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
        assert_eq!(
            serve_args(8765, false),
            ["serve", "--port", "8765", "--exit-with-stdin"]
        );
        let dev = serve_args(8765, true);
        assert_eq!(&dev[4..], ["--allow-origin", DEV_ORIGIN]);
    }

    #[test]
    fn the_engine_runs_in_its_sandbox_when_there_is_one() {
        let engine = Path::new("/p/.venv/bin/privacy-engine");
        let (program, args) = engine_command(
            engine,
            serve_args(8765, false),
            Some(Path::new(SANDBOX_EXEC)),
        );
        assert_eq!(program, Path::new(SANDBOX_EXEC));
        assert_eq!(
            args[..3],
            ["-p", ENGINE_PROFILE, "/p/.venv/bin/privacy-engine"]
        );
        assert_eq!(args[3..], serve_args(8765, false));
        let (program, args) = engine_command(engine, serve_args(8765, false), None);
        assert_eq!(program, engine);
        assert_eq!(args, serve_args(8765, false));
    }

    #[test]
    fn the_profile_denies_the_network_and_the_resolver() {
        assert!(ENGINE_PROFILE.contains("(deny network*)"));
        assert!(ENGINE_PROFILE.contains("com.apple.dnssd.service"));
        assert!(!ENGINE_PROFILE.contains("network-outbound"));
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

    #[test]
    fn hmac_matches_rfc_4231() {
        // Test cases 1, 2 and 6 (a key longer than a block).
        assert_eq!(
            hex(&hmac_sha256(&[0x0b; 20], b"Hi There")),
            "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
        );
        assert_eq!(
            hex(&hmac_sha256(b"Jefe", b"what do ya want for nothing?")),
            "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
        );
        assert_eq!(
            hex(&hmac_sha256(
                &[0xaa; 131],
                b"Test Using Larger Than Block-Size Key - Hash Key First"
            )),
            "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54"
        );
    }

    #[test]
    fn the_proof_is_the_engines() {
        // The same value as engine.api.security.server_proof("t" * 43, "n0nce-…").
        let token = "t".repeat(43);
        assert_eq!(
            expected_proof(&token, "n0nce-of-the-client_0123456789"),
            "b0297bbdd50f03f9d0ba4617c28f9234a7d9f27a30ade169043501789894265f"
        );
    }

    #[test]
    fn only_a_200_with_the_right_proof_is_valid() {
        let ok = |body: &str| format!("HTTP/1.1 200 OK\r\ncontent-type: x\r\n\r\n{body}");
        assert_eq!(
            check_answer(ok(r#"{"proof":"abc"}"#).as_bytes(), "abc"),
            Proof::Valid
        );
        assert_eq!(
            check_answer(ok(r#"{"proof":"abd"}"#).as_bytes(), "abc"),
            Proof::Invalid
        );
        assert_eq!(
            check_answer(ok(r#"{"proof":"ab"}"#).as_bytes(), "abc"),
            Proof::Invalid
        );
        assert_eq!(
            check_answer(ok("not json").as_bytes(), "abc"),
            Proof::Invalid
        );
        assert_eq!(check_answer(ok("{}").as_bytes(), "abc"), Proof::Invalid);
        let refused = "HTTP/1.1 401 Unauthorized\r\n\r\n{\"proof\":\"abc\"}";
        assert_eq!(check_answer(refused.as_bytes(), "abc"), Proof::Invalid);
        assert_eq!(check_answer(b"garbage", "abc"), Proof::Invalid);
    }

    #[test]
    fn a_program_without_the_token_is_not_the_engine() {
        // A stand-in on a free port that answers like the engine, with another token.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            for _ in 0..2 {
                let (mut stream, _) = listener.accept().unwrap();
                // The whole request, as a server reads it, before answering.
                let mut request = Vec::new();
                let mut byte = [0u8; 1];
                while !request.ends_with(b"\r\n\r\n") && stream.read(&mut byte).unwrap() == 1 {
                    request.push(byte[0]);
                }
                let line = String::from_utf8_lossy(&request).to_string();
                let nonce = line
                    .split("nonce=")
                    .nth(1)
                    .unwrap()
                    .split(' ')
                    .next()
                    .unwrap();
                let proof = expected_proof("the-real-token-of-this-stand-in-0123456789", nonce);
                let body = format!("{{\"proof\":\"{proof}\"}}");
                let _ = write!(
                    stream,
                    "HTTP/1.1 200 OK\r\ncontent-length: {}\r\n\r\n{body}",
                    body.len()
                );
            }
        });
        let token = "the-real-token-of-this-stand-in-0123456789";
        assert_eq!(handshake(port, token).unwrap(), Proof::Valid);
        assert_eq!(handshake(port, &"x".repeat(43)).unwrap(), Proof::Invalid);
        server.join().unwrap();
    }

    /// Against a real engine: `PRIVACY_ENGINE_TEST_PORT` and `PRIVACY_ENGINE_HOME` of a
    /// running `privacy-engine serve`. Run with `cargo test -- --ignored`.
    #[test]
    #[ignore = "needs a running engine"]
    fn a_running_engine_proves_its_token() {
        let port: u16 = env::var("PRIVACY_ENGINE_TEST_PORT")
            .unwrap()
            .parse()
            .unwrap();
        let token = read_token(&app_data_dir().unwrap().join(TOKEN_FILE)).unwrap();
        assert_eq!(handshake(port, &token).unwrap(), Proof::Valid);
        assert_eq!(handshake(port, &"x".repeat(43)).unwrap(), Proof::Invalid);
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

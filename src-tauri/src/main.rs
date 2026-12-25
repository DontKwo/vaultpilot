#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use adt_tauri_host::{acquire_single_instance, attach_parent_console_if_needed, HostCliOptions};
use serde_json::{json, Value};
#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

struct WorkerGuard(Option<Child>);

impl Drop for WorkerGuard {
    fn drop(&mut self) {
        if let Some(mut child) = self.0.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn emit_stdout(msg: &str) {
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{msg}");
    let _ = out.flush();
}

fn emit_stderr(msg: &str) {
    let mut err = std::io::stderr().lock();
    let _ = writeln!(err, "{msg}");
    let _ = err.flush();
}

fn worker_binary_name() -> &'static str {
    if cfg!(windows) {
        "vaultpilot-worker.exe"
    } else {
        "vaultpilot-worker"
    }
}

fn resolve_worker_command(extra_args: &[String]) -> Option<(PathBuf, Vec<String>, PathBuf)> {
    if let Ok(exe_path) = env::current_exe() {
        if let Some(parent) = exe_path.parent() {
            let sibling = parent.join(worker_binary_name());
            if sibling.is_file() {
                return Some((sibling, extra_args.to_vec(), parent.to_path_buf()));
            }
        }
    }
    let cwd = env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let mut roots = vec![cwd.clone()];
    if let Ok(exe_path) = env::current_exe() {
        for anc in exe_path.ancestors().skip(1).take(4) {
            roots.push(anc.to_path_buf());
        }
    }
    for root in roots {
        let entry = root.join("src").join("vaultpilot").join("cli.py");
        if !entry.is_file() {
            continue;
        }
        let venv_py = if cfg!(windows) {
            root.join(".venv").join("Scripts").join("python.exe")
        } else {
            root.join(".venv").join("bin").join("python")
        };
        let py_bin = if venv_py.is_file() {
            venv_py
        } else {
            PathBuf::from(if cfg!(windows) { "python" } else { "python3" })
        };
        let mut args = vec!["-m".to_string(), "vaultpilot.cli".to_string()];
        args.extend(extra_args.iter().cloned());
        return Some((py_bin, args, root));
    }
    None
}

fn spawn_hidden_command(bin: &Path, args: &[String], work_dir: &Path) -> std::io::Result<Child> {
    let mut cmd = Command::new(bin);
    cmd.args(args)
        .current_dir(work_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());
    let src_dir = work_dir.join("src");
    if src_dir.is_dir() {
        cmd.env("PYTHONPATH", src_dir);
    }
    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn()
}

fn start_worker_server(extra_args: &[String]) -> Result<(Child, String), String> {
    let mut args = vec![
        "--headless".to_string(),
        "--host".to_string(),
        "127.0.0.1".to_string(),
        "--port".to_string(),
        "0".to_string(),
    ];
    args.extend(extra_args.iter().cloned());
    let (bin, full_args, work_dir) = resolve_worker_command(&args).ok_or_else(|| {
        "Unable to locate vaultpilot-worker binary or Python entrypoint.".to_string()
    })?;
    let mut child = spawn_hidden_command(&bin, &full_args, &work_dir).map_err(|err| {
        format!(
            "Failed to start VaultPilot worker ({}): {err}",
            bin.display()
        )
    })?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "Worker did not expose stdout for URL discovery.".to_string())?;
    let reader = BufReader::new(stdout);
    let deadline = Instant::now() + Duration::from_secs(20);
    for line in reader.lines() {
        if Instant::now() > deadline {
            break;
        }
        let text = match line {
            Ok(v) => v,
            Err(_) => break,
        };
        if let Some(pos) = text.find("http://127.0.0.1:") {
            let url = text[pos..].trim().to_string();
            return Ok((child, url));
        }
    }
    let _ = child.kill();
    let _ = child.wait();
    Err("Timed out waiting for VaultPilot backend HTTP URL.".to_string())
}

#[tauri::command]
fn pick_directory(initial_dir: String) -> Value {
    let mut dialog = rfd::FileDialog::new();
    let trimmed = initial_dir.trim();
    if !trimmed.is_empty() && Path::new(trimmed).is_dir() {
        dialog = dialog.set_directory(trimmed);
    }
    match dialog.pick_folder() {
        Some(path) => json!({ "ok": true, "path": path.to_string_lossy().into_owned() }),
        None => json!({ "ok": false, "cancelled": true }),
    }
}

fn build_self_test_payload(elapsed_ms: f64) -> Value {
    let worker_present = resolve_worker_command(&[]).is_some();
    json!({
        "ready": true,
        "app": "VaultPilot",
        "version": env!("CARGO_PKG_VERSION"),
        "desktop_runtime": "tauri-v2",
        "worker_available": worker_present,
        "startup_ms": (elapsed_ms * 10.0).round() / 10.0,
        "findings": [],
    })
}

fn run_self_test() -> i32 {
    let t0 = Instant::now();
    let payload = build_self_test_payload(t0.elapsed().as_secs_f64() * 1000.0);
    let serialized = serde_json::to_string_pretty(&payload).unwrap_or_else(|_| payload.to_string());
    let _ = fs::write("selftest_result.json", format!("{serialized}\n"));
    emit_stdout(&serialized);
    0
}

fn is_cli_subcommand(arg: &str) -> bool {
    matches!(
        arg,
        "--headless"
            | "autopilot"
            | "configure"
            | "setup"
            | "run"
            | "sync-diffs"
            | "search"
            | "immich"
            | "storage"
            | "sidecars"
            | "portable"
            | "supervisor"
    )
}

fn auto_portable_config() -> Option<PathBuf> {
    let exe_path = env::current_exe().ok()?;
    for anc in exe_path.ancestors().skip(1).take(3) {
        let direct = anc.join("config.yaml");
        if anc.file_name().is_some_and(|n| n == ".vaultpilot") && direct.is_file() {
            return Some(direct);
        }
        let nested = anc.join(".vaultpilot").join("config.yaml");
        if nested.is_file() {
            return Some(nested);
        }
    }
    None
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.iter().any(|arg| arg == "--help" || arg == "-h")
        && !args.first().is_some_and(|a| is_cli_subcommand(a))
    {
        let mut opts = HostCliOptions::default();
        opts.show_help = true;
        attach_parent_console_if_needed(&opts);
        emit_stdout("VaultPilot Desktop (Tauri v2)\nUsage: VaultPilot [--self-test] [--version] [--help] [--config PATH]");
        return;
    }
    if args.iter().any(|arg| arg == "--version" || arg == "-V") {
        let mut opts = HostCliOptions::default();
        opts.show_version = true;
        attach_parent_console_if_needed(&opts);
        emit_stdout(&format!("vaultpilot {}", env!("CARGO_PKG_VERSION")));
        return;
    }
    if args.iter().any(|arg| arg == "--self-test") {
        let mut opts = HostCliOptions::default();
        opts.self_test = true;
        attach_parent_console_if_needed(&opts);
        std::process::exit(run_self_test());
    }

    if args.first().is_some_and(|a| is_cli_subcommand(a)) {
        let mut opts = HostCliOptions::default();
        opts.headless = true;
        attach_parent_console_if_needed(&opts);
        let Some((bin, full_args, work_dir)) = resolve_worker_command(&args) else {
            emit_stderr("Unable to locate vaultpilot-worker backend.");
            std::process::exit(1);
        };
        let status = Command::new(&bin)
            .args(&full_args)
            .current_dir(&work_dir)
            .status();
        match status {
            Ok(s) => std::process::exit(s.code().unwrap_or(1)),
            Err(err) => {
                emit_stderr(&format!("Failed to run worker: {err}"));
                std::process::exit(1);
            }
        }
    }

    let _instance = match acquire_single_instance("vaultpilot-desktop") {
        Ok(guard) => guard,
        Err(err) => {
            emit_stderr(&err.to_string());
            std::process::exit(1);
        }
    };

    let mut cfg_args: Vec<String> = Vec::new();
    let mut iter = args.iter();
    while let Some(arg) = iter.next() {
        if arg == "--config" || arg == "--archive" {
            if let Some(val) = iter.next() {
                cfg_args.push(arg.clone());
                cfg_args.push(val.clone());
            }
        }
    }
    if cfg_args.is_empty() {
        if let Some(portable_cfg) = auto_portable_config() {
            cfg_args.push("--config".to_string());
            cfg_args.push(portable_cfg.to_string_lossy().into_owned());
        }
    }

    let (worker_child, server_url) = match start_worker_server(&cfg_args) {
        Ok(pair) => pair,
        Err(err) => {
            emit_stderr(&err);
            std::process::exit(1);
        }
    };
    let _worker_guard = WorkerGuard(Some(worker_child));
    let parsed_url: tauri::Url = server_url.parse().unwrap_or_else(|err| {
        emit_stderr(&format!("Invalid local server URL '{server_url}': {err}"));
        std::process::exit(1);
    });

    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![pick_directory])
        .setup(move |app| {
            let win = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::External(parsed_url),
            )
            .title("VaultPilot")
            .inner_size(1240.0, 840.0)
            .min_inner_size(360.0, 560.0)
            .build()?;
            drop(win.set_focus());
            Ok(())
        })
        .run(tauri::generate_context!())
        .unwrap_or_else(|err| {
            emit_stderr(&format!("VaultPilot desktop runtime failed: {err}"));
            std::process::exit(1);
        });
}

#[cfg(test)]
mod tests {
    #[test]
    fn self_test_reports_tauri_runtime() {
        let payload = super::build_self_test_payload(1.5);
        assert_eq!(payload["ready"], true);
        assert_eq!(payload["app"], "VaultPilot");
        assert_eq!(payload["desktop_runtime"], "tauri-v2");
    }
}

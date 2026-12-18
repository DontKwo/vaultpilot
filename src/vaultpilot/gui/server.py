"""Cross-platform PyWebView launcher, local HTTP dashboard server, self-test, and screenshot runner."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import importlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import urllib.parse
import webbrowser

from vaultpilot import __version__
from vaultpilot.config import load_config
from vaultpilot.gui.api import VaultPilotApi
from vaultpilot.gui.theme import WINDOW_BACKGROUND
from vaultpilot.media_ops import render_thumbnail
from vaultpilot.preflight import whisper_importable

_LOGGER = logging.getLogger(__name__)
_MAX_BODY_BYTES = 1_048_576
_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


def _build_allowed_hosts(port: int, extra_hosts: str = "") -> set[str]:
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    raw_extra = f"{extra_hosts},{os.environ.get('VAULTPILOT_ALLOWED_HOSTS', '')}"
    for entry in raw_extra.split(","):
        cleaned = entry.strip().lower()
        if cleaned:
            allowed.add(cleaned)
            if ":" not in cleaned:
                allowed.add(f"{cleaned}:{port}")
    return allowed


def _request_allowed(headers: Any, port: int, extra_hosts: str = "") -> bool:
    # Accept only loopback or configured reverse-proxy Host and Origin headers.
    allowed_hosts = _build_allowed_hosts(port, extra_hosts=extra_hosts)
    req_host = str(headers.get("Host", "")).lower()
    host_only = req_host.split(":", 1)[0]
    if req_host not in allowed_hosts and host_only not in allowed_hosts:
        return False
    origin = headers.get("Origin")
    if origin is not None:
        origin_lower = origin.lower()
        allowed_origins = {f"http://{host}" for host in allowed_hosts} | {f"https://{host}" for host in allowed_hosts}
        if origin_lower not in allowed_origins:
            return False
    return headers.get("Sec-Fetch-Site", "same-origin") in {"same-origin", "none"}


def resolve_project_root() -> Path:
    # Return repository root or PyInstaller bundle directory.
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[3]


def _gui_dir() -> Path:
    frozen_gui = resolve_project_root() / "vaultpilot" / "gui"
    if frozen_gui.is_dir():
        return frozen_gui
    return Path(__file__).resolve().parent


def _assets_dir() -> Path:
    return resolve_project_root() / "assets"


def _make_handler(
    api: VaultPilotApi,
    gui_root: Path,
    assets_root: Path,
    config_path: Path | None,
    api_token: str,
) -> type[BaseHTTPRequestHandler]:
    gui_resolved = gui_root.resolve()
    allowed_assets: dict[str, Path] = (
        {path.relative_to(gui_resolved).as_posix(): path for path in gui_resolved.rglob("*") if path.is_file()}
        if gui_resolved.is_dir()
        else {}
    )
    logo_path = assets_root.resolve() / "logo.png"

    class VaultPilotHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _extra_hosts(self) -> str:
            return str(load_config(config_path).allowed_hosts or "")

        def _token_valid(self, query_token: str = "") -> bool:
            header_token = str(self.headers.get("X-VaultPilot-Token") or "")
            candidate = header_token or query_token
            return bool(candidate) and hmac.compare_digest(candidate, api_token)

        def _send(self, code: int, body: bytes, content_type: str, close: bool = False) -> None:
            if close:
                self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if close:
                self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as exc:
                _LOGGER.debug("Client closed HTTP socket early: %s", exc)

        def _send_post_error(self, code: int, body: bytes, content_type: str) -> None:
            # Drain short unread request payload so Windows TCP clients read 4xx cleanly without RST.
            try:
                raw_len = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raw_len = 0
            if 0 < raw_len <= 65_536:
                try:
                    self.rfile.read(raw_len)
                except OSError as exc:
                    _LOGGER.debug("Socket drain interrupted before HTTP error: %s", exc)
            self._send(code, body, content_type, close=True)

        def do_GET(self) -> None:  # noqa: N802
            if not _request_allowed(self.headers, self.server.server_address[1], extra_hosts=self._extra_hosts()):
                self._send(403, b"Forbidden", "text/plain", close=True)
                return
            path_part = self.path.split("?", 1)[0].lstrip("/") or "index.html"
            if path_part == "logo.png":
                if logo_path.is_file():
                    self._send(200, logo_path.read_bytes(), "image/png")
                    return
            if path_part == "thumb":
                qs = urllib.parse.parse_qs(self.path.partition("?")[2])
                query_token = qs.get("token", [""])[0]
                if not self._token_valid(query_token):
                    self._send(403, b"Forbidden", "text/plain", close=True)
                    return
                rel = qs.get("rel", [""])[0]
                jpeg = render_thumbnail(load_config(config_path).archive_dir, rel)
                if jpeg is None:
                    self._send(404, b"Not found", "text/plain")
                else:
                    self._send(200, jpeg, "image/jpeg")
                return
            target = allowed_assets.get(path_part)
            if target is None or not target.is_file():
                self._send(404, b"Not found", "text/plain")
                return
            ctype = _MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            raw_bytes = target.read_bytes()
            if path_part == "index.html":
                html_text = raw_bytes.decode("utf-8")
                meta_tag = f'<meta name="vaultpilot-token" content="{api_token}" />\n</head>'
                html_text = html_text.replace("</head>", meta_tag, 1)
                raw_bytes = html_text.encode("utf-8")
            self._send(200, raw_bytes, ctype)

        def do_POST(self) -> None:  # noqa: N802
            if not _request_allowed(self.headers, self.server.server_address[1], extra_hosts=self._extra_hosts()):
                self._send_post_error(403, b'{"ok":false,"message":"Forbidden origin"}', "application/json")
                return
            if not self._token_valid():
                self._send_post_error(403, b'{"ok":false,"message":"Missing or invalid API token"}', "application/json")
                return
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                self._send_post_error(415, b'{"ok":false,"message":"Content-Type must be application/json"}', "application/json")
                return
            if not self.path.startswith("/api/"):
                self._send_post_error(404, b'{"ok":false}', "application/json")
                return
            method_name = self.path[len("/api/") :]
            if method_name.startswith("_") or not hasattr(api, method_name):
                self._send_post_error(404, b'{"ok":false,"message":"Unknown method"}', "application/json")
                return
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                self._send_post_error(400, b'{"ok":false,"message":"Invalid Content-Length"}', "application/json")
                return
            if length < 0 or length > _MAX_BODY_BYTES:
                self._send_post_error(413, b'{"ok":false,"message":"Payload too large"}', "application/json")
                return
            try:
                raw = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                params = payload.get("params", []) if isinstance(payload, dict) else []
                result = getattr(api, method_name)(*params)
                self._send(200, json.dumps(result).encode("utf-8"), "application/json")
            except ValueError as exc:
                err_body = json.dumps({"ok": False, "message": str(exc)}).encode("utf-8")
                self._send(400, err_body, "application/json", close=True)
            except Exception as exc:
                _LOGGER.debug("API call %s error: %s", method_name, exc)
                err_body = json.dumps({"ok": False, "message": f"Operation error: {exc}"}).encode("utf-8")
                self._send(500, err_body, "application/json", close=True)

    return VaultPilotHandler


def start_local_server(
    config_path: Path | None = None,
    port: int = 0,
    host: str = "127.0.0.1",
) -> tuple[ThreadingHTTPServer, str, VaultPilotApi]:
    # Start local HTTP server bound to host (loopback 127.0.0.1 by default).
    api = VaultPilotApi(config_path=config_path)
    api_token = secrets.token_urlsafe(32)
    api.api_token = api_token  # type: ignore[attr-defined]
    handler = _make_handler(api, _gui_dir(), _assets_dir(), config_path, api_token)
    server = ThreadingHTTPServer((host, port), handler)
    server.api_token = api_token  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    actual_port = server.server_address[1]
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    return server, f"http://{display_host}:{actual_port}", api


def _find_browser() -> str | None:
    if sys.platform == "win32":
        for root_env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(root_env, "")
            if not root:
                continue
            for rel in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")):
                cand = Path(root).joinpath(*rel)
                if cand.is_file():
                    return str(cand)
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _can_load_gtk_webkit() -> bool:
    # Verify both GTK3 and WebKit2 GObject typelibs load before advertising the gtk backend.
    try:
        gi = importlib.import_module("gi")
        gi.require_version("Gtk", "3.0")
        loaded_webkit = False
        for api_ver in ("4.1", "4.0"):
            try:
                gi.require_version("WebKit2", api_ver)
                loaded_webkit = True
                break
            except ValueError:
                continue
        if not loaded_webkit:
            return False
        importlib.import_module("gi.repository.Gtk")
        importlib.import_module("gi.repository.WebKit2")
        return True
    except (ImportError, ValueError, OSError, RuntimeError):
        return False


def detect_webview_backend() -> str:
    # Name the window backend pywebview can use here, or "browser" when none loads cleanly.
    if sys.platform == "win32":
        return "edgechromium"
    if sys.platform == "darwin":
        return "cocoa"
    if _can_load_gtk_webkit():
        return "gtk"
    if importlib.util.find_spec("qtpy") is not None:
        return "qt"
    return "browser"


def run_self_test(config_path: Path | None = None, out_path: Path | None = None) -> int:
    # Verify GUI HTTP serving, API state retrieval, and headless browser DOM readiness.
    server, url, api = start_local_server(config_path=config_path)
    try:
        state = api.get_state()
        result: dict[str, Any] = {
            "ready": True,
            "version": __version__,
            "url": url,
            "platform": state["preflight"]["platform"],
            "webview_backend": detect_webview_backend(),
            "whisper_importable": whisper_importable(),
            "recommended_vlm": state["preflight"]["recommended"]["vlm_model"],
            "findings": [],
        }
        browser = _find_browser()
        if browser:
            dom_text = ""
            with tempfile.TemporaryDirectory(prefix="vaultpilot-selftest-", ignore_cleanup_errors=True) as profile_dir:
                try:
                    res = subprocess.run(
                        [browser, "--headless", "--disable-gpu", f"--user-data-dir={profile_dir}", "--virtual-time-budget=2500", "--dump-dom", url],
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    dom_text = res.stdout
                except subprocess.TimeoutExpired:
                    result["findings"].append({"severity": "error", "message": "Headless browser did not finish within 60 s."})
            if dom_text and "VaultPilot" not in dom_text:
                result["findings"].append({"severity": "error", "message": "Rendered DOM missing VaultPilot marker."})
        target = out_path or Path("selftest_result.json")
        target.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 1 if result["findings"] else 0
    finally:
        server.shutdown()


def capture_screenshot(output_path: Path, config_path: Path | None = None, width: int = 1280, height: int = 840) -> int:
    # Render live GUI into a PNG screenshot using Playwright or headless Chromium/Edge.
    output_path.parent.mkdir(parents=True, exist_ok=True)
    server, url, _ = start_local_server(config_path=config_path)
    try:
        if importlib.util.find_spec("playwright") is not None:
            try:
                pw_mod = importlib.import_module("playwright.sync_api")
                with pw_mod.sync_playwright() as pw:
                    try:
                        browser_pw = pw.chromium.launch()
                    except Exception:
                        browser_pw = pw.chromium.launch(channel="msedge")
                    page = browser_pw.new_page(viewport={"width": width, "height": height})
                    page.goto(url, wait_until="networkidle")
                    page.wait_for_function("Boolean(window.VAULTPILOT && window.VAULTPILOT.ready)")
                    page.screenshot(path=str(output_path), full_page=False)
                    browser_pw.close()
                    return 0
            except Exception as exc:
                _LOGGER.debug("Playwright screenshot fallback to headless browser: %s", exc)
        browser = _find_browser()
        if not browser:
            return 1
        subprocess.run(
            [
                browser,
                "--headless",
                "--disable-gpu",
                "--virtual-time-budget=3500",
                f"--window-size={width},{height}",
                f"--screenshot={output_path.resolve()}",
                url,
            ],
            capture_output=True,
            timeout=30,
            check=False,
        )
        time.sleep(0.5)
        return 0 if output_path.is_file() else 1
    finally:
        server.shutdown()


def _serve_in_browser(server: ThreadingHTTPServer, url: str) -> int:
    # Open the dashboard in the default browser and serve until Ctrl+C.
    if sys.stdout is not None:
        sys.stdout.write(f"VaultPilot dashboard: {url} (press Ctrl+C to stop)\n")
        sys.stdout.flush()
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        server.shutdown()


def launch_desktop_gui(config_path: Path | None = None) -> int:
    # Start PyWebView desktop application window bound to VaultPilotApi.
    server, url, api = start_local_server(config_path=config_path)
    if detect_webview_backend() == "browser" or os.environ.get("VAULTPILOT_BROWSER") == "1":
        return _serve_in_browser(server, url)
    import webview  # noqa: 13 (lazy PyWebView load skips CLR/GTK initialization during CLI or self-test)

    icon_file = _assets_dir() / ("icon.ico" if sys.platform == "win32" else "icon.png")
    window_kwargs: dict[str, Any] = {
        "title": "VaultPilot",
        "url": url,
        "js_api": api,
        "width": 1220,
        "height": 820,
        "min_size": (360, 560),
        "background_color": WINDOW_BACKGROUND,
    }
    webview.create_window(**window_kwargs)
    start_kwargs: dict[str, Any] = {}
    if icon_file.is_file():
        start_kwargs["icon"] = str(icon_file)
    try:
        webview.start(**start_kwargs)
    finally:
        server.shutdown()
    return 0

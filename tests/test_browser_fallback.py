"""Tests for the browser fallback when no window backend exists."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from vaultpilot.config import AppConfig, save_config
from vaultpilot.gui import server as gui_server


def _interrupt(_seconds: float) -> None:
    raise KeyboardInterrupt


def test_gui_falls_back_to_browser_without_window_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = tmp_path / "config.yaml"
    save_config(AppConfig(work_dir=str(tmp_path / "work")), cfg_path)
    opened: list[str] = []
    monkeypatch.setattr(gui_server, "detect_webview_backend", lambda: "browser")
    monkeypatch.setattr(gui_server.webbrowser, "open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(gui_server.time, "sleep", _interrupt)
    assert gui_server.launch_desktop_gui(config_path=cfg_path) == 0
    assert opened[0].startswith("http://127.0.0.1:")


def test_detect_webview_backend_skips_gtk_when_typelibs_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_import(name: str, *_args: object, **_kwargs: object) -> object:
        if name == "gi":
            def require_version(_ns: str, _ver: str) -> None:
                raise ValueError("Namespace Gtk not available")

            return SimpleNamespace(require_version=require_version)
        raise ImportError(name)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(gui_server.importlib, "import_module", fake_import)
    monkeypatch.setattr(gui_server.importlib.util, "find_spec", lambda _name: None)
    assert gui_server.detect_webview_backend() == "browser"

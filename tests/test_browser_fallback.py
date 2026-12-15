"""Tests for the browser fallback when no window backend exists."""
from pathlib import Path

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

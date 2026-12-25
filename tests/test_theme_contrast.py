"""Tests that both themes keep WCAG AA contrast and that no color bypasses the tokens."""
import re
from pathlib import Path

import pytest

_STYLES_DIR = Path(__file__).resolve().parents[1] / "ui" / "src" / "styles"
_THEME_CSS = (_STYLES_DIR / "theme.css").read_text(encoding="utf-8")
_STYLES_CSS = (_STYLES_DIR / "app.css").read_text(encoding="utf-8")
_BLOCKS = {
    "dark": re.search(r":root\s*\{(.*?)\}", _THEME_CSS, re.DOTALL),
    "light": re.search(r':root\[data-theme="light"\]\s*\{(.*?)\}', _THEME_CSS, re.DOTALL),
}
_TEXT_PAIRS = [
    ("text", "bg"),
    ("text", "surface"),
    ("text", "surface-alt"),
    ("text-muted", "bg"),
    ("text-muted", "surface"),
    ("text-muted", "surface-alt"),
    ("accent-ink", "accent"),
    ("accent-ink", "accent-hover"),
    ("danger-ink", "danger-surface"),
    ("danger-text", "surface-alt"),
    ("warn-text", "warn-surface"),
    ("warn-text", "surface"),
    ("log-text", "log-bg"),
    ("accent-text", "surface"),
]
_UI_PAIRS = [("border-input", "bg"), ("border-input", "surface"), ("focus", "bg"), ("focus", "surface")]


def _tokens(theme: str) -> dict[str, str]:
    block = _BLOCKS[theme]
    assert block is not None
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", block.group(1)))


def _luminance(hex_color: str) -> float:
    linear: list[float] = []
    for offset in (1, 3, 5):
        chan = int(hex_color[offset : offset + 2], 16) / 255
        if chan <= 0.03928:
            linear.append(chan / 12.92)
        else:
            scaled = (chan + 0.055) / 1.055
            linear.append(scaled**2.4)
    term_r = 0.2126 * linear[0]
    term_g = 0.7152 * linear[1]
    term_b = 0.0722 * linear[2]
    return term_r + term_g + term_b


def _ratio(fg_color: str, bg_color: str) -> float:
    bright, dark = sorted([_luminance(fg_color), _luminance(bg_color)], reverse=True)
    num = bright + 0.05
    denom = dark + 0.05
    return num / denom


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize(("pairs", "minimum"), [(_TEXT_PAIRS, 4.5), (_UI_PAIRS, 3.0)])
def test_token_pairs_meet_contrast(theme: str, pairs: list[tuple[str, str]], minimum: float) -> None:
    tokens = _tokens(theme)
    for fg_key, bg_key in pairs:
        assert _ratio(tokens[fg_key], tokens[bg_key]) >= minimum, f"{theme}: {fg_key} on {bg_key}"


def test_no_color_outside_token_blocks() -> None:
    remaining_css = _THEME_CSS + "\n" + _STYLES_CSS
    for block in _BLOCKS.values():
        assert block is not None
        remaining_css = remaining_css.replace(block.group(0), "")
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", remaining_css) == []

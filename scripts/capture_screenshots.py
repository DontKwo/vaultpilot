"""Capture README screenshots, or print UI metrics, from a local VaultPilot server."""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import Browser, Page, Playwright, sync_playwright

from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.server import start_local_server

_TABS = ["autopilot", "setup", "pipeline", "immich", "search", "supervisor"]
_CHECK_SIZES = [(360, 800), (768, 1024), (1440, 900), (1920, 1080)]
_SAMPLES = [
    ("2019/lake-trip/canoe.jpg", "2019-07-04", (37, 99, 235), "Two people paddle a red canoe across a calm lake at sunset.", ["canoe", "lake", "sunset"]),
    ("2019/lake-trip/campfire.jpg", "2019-07-05", (217, 119, 6), "A family sits around a campfire beside the lake shore.", ["campfire", "lake", "family"]),
    ("2012/birthday/cake.jpg", "2012-03-18", (190, 24, 93), "A child blows out seven candles on a chocolate cake.", ["birthday", "cake", "candles"]),
    ("1998/scans/garden.jpg", "1998-06-01", (21, 128, 61), "A scanned print of a garden with a wooden bench by a lake path.", ["garden", "bench", "scan"]),
]
_METRICS_JS = """() => {
  const visible = (el) => el.offsetParent !== null;
  const heights = (sel) => Array.from(document.querySelectorAll(sel)).filter(visible).map((el) => Math.round(el.getBoundingClientRect().height));
  return {
    scroll: document.documentElement.scrollWidth > window.innerWidth ? 1 : 0,
    buttons: Math.min(9999, ...heights(".btn, .tab-btn")),
    rows: Math.min(9999, ...heights(".check-row label")),
  };
}"""


def _seed_demo(root: Path) -> Path:
    # Build a demo archive, index and config under root using relative folder names.
    os.chdir(root)
    db = ArchiveDatabase(Path("demo-work"))
    for rel, date_iso, color, summary, tags in _SAMPLES:
        target = Path("demo-archive") / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", (640, 480), color=color)
        ImageDraw.Draw(img).text((24, 24), "Sample image", fill=(255, 255, 255))
        img.save(target, format="JPEG")
        db.upsert_fts_entry(rel, date_iso, [], {"summary": summary, "tags": tags}, "", media_type="image")
    db.upsert_audit_item("2022/lake-trip/dock_walkthrough.mp4", "demo_vid_sha", 4096, "video", corrupt=False)
    db.set_whisper_result(
        "2022/lake-trip/dock_walkthrough.mp4",
        "Walk down to the wooden lake dock before sunset.",
        segments=[{"start": 0.0, "end": 3.5, "text": "Walk down to the wooden lake dock before sunset."}],
    )
    db.upsert_fts_entry(
        "2022/lake-trip/dock_walkthrough.mp4",
        "2022-07-08",
        ["Sam"],
        {"summary": "Evening video walk down the wooden dock by the lake.", "tags": ["lake", "video", "dock"]},
        "Walk down to the wooden lake dock before sunset.",
        media_type="video",
    )
    cfg_path = Path("demo-config.yaml")
    save_config(AppConfig(archive_dir="demo-archive", work_dir="demo-work", immich_dir="demo-immich"), cfg_path)
    return cfg_path.resolve()


def _launch_browser(pw_inst: Playwright) -> Browser:
    # Prefer bundled Playwright Chromium, falling back to Edge on Windows hosts without it.
    try:
        return pw_inst.chromium.launch()
    except Exception:  # noqa: BLE001
        return pw_inst.chromium.launch(channel="msedge")


def _capture_pass(
    browser: Browser,
    url: str,
    scheme: str,
    width: int,
    height: int,
    query: str,
    check_only: bool,
    out_dir: Path,
    totals: dict[str, int],
) -> None:
    # Render all tabs for one viewport and color scheme, updating UI metrics or writing PNGs.
    def _count_error(msg: object) -> None:
        totals["console_errors"] += 1 if getattr(msg, "type", "") == "error" else 0

    page: Page = browser.new_page(viewport={"width": width, "height": height}, color_scheme=scheme)
    try:
        page.on("console", _count_error)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_function("Boolean(window.VAULTPILOT && window.VAULTPILOT.ready)")
        for idx, tab in enumerate(_TABS, start=1):
            page.click(f'[data-testid="tabs.{tab}"]')
            if tab == "search":
                page.fill('[data-testid="search.query_input"]', query)
                page.click('[data-testid="search.submit_btn"]')
                page.wait_for_timeout(800)
            if check_only:
                found = page.evaluate(_METRICS_JS)
                totals["horizontal_scroll"] += found["scroll"]
                totals["min_button_height"] = min(totals["min_button_height"], found["buttons"])
                totals["min_checkbox_row"] = min(totals["min_checkbox_row"], found["rows"])
            else:
                out_dir.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out_dir / f"{idx:02d}_{tab}_{scheme}.png"))
    finally:
        page.close()


def main() -> int:
    # Drive every tab in both color schemes; write PNG files or print metrics.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="assets/screenshots")
    parser.add_argument("--config", default="", help="Config of a real enriched archive; default is built-in demo data")
    parser.add_argument("--query", default="lake")
    parser.add_argument("--check", action="store_true", help="Print UI metrics and write no files")
    args = parser.parse_args()
    out_dir = Path(args.out).resolve()
    origin = Path.cwd()
    totals: dict[str, int] = {"horizontal_scroll": 0, "min_button_height": 9999, "min_checkbox_row": 9999, "console_errors": 0}

    with tempfile.TemporaryDirectory(prefix="vaultpilot-shots-", ignore_cleanup_errors=True) as temp_dir:
        cfg_path = Path(args.config).resolve() if args.config else _seed_demo(Path(temp_dir))
        server, url, _ = start_local_server(config_path=cfg_path)
        try:
            with sync_playwright() as playwright_ctx:
                browser = _launch_browser(playwright_ctx)
                try:
                    sizes = _CHECK_SIZES if args.check else [(1440, 900)]
                    for scheme in ("dark", "light"):
                        for width, height in sizes:
                            _capture_pass(browser, url, scheme, width, height, args.query, args.check, out_dir, totals)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            os.chdir(origin)
    if args.check:
        for metric_name, metric_value in totals.items():
            sys.stdout.write(f"{metric_name} {metric_value}\n")
        return 0
    shutil.copyfile(out_dir / "05_search_dark.png", out_dir / "hero.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())

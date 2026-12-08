"""Capture section screenshots of the running Streamlit app into docs/images/.

Usage (Streamlit must already be running on http://localhost:8501):

    pip install playwright httpx
    python scripts/capture_screenshots.py

Uses the locally installed Google Chrome (channel="chrome"), so no
`playwright install` browser download is needed.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

APP_URL = "http://localhost:8501"
OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "images"

# (file name, section heading to scroll to; None = top of page)
SHOTS = [
    ("01_overview.png", None),
    ("02_address_search.png", "搜尋與定位"),
    ("03_map_ranking.png", "區域地圖總覽"),
    ("04_region_ai.png", "AI 與單區分析"),
    ("05_compare.png", "區域比較與匯出"),
]


def wait_for_app(timeout_s: int = 60) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            httpx.get(f"{APP_URL}/_stcore/health", timeout=2).raise_for_status()
            return
        except httpx.HTTPError:
            time.sleep(1)
    sys.exit(f"Streamlit is not reachable at {APP_URL}")


def main() -> None:
    wait_for_app()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.goto(APP_URL, wait_until="networkidle")
        page.wait_for_selector("text=區域比較與匯出", timeout=60000)
        page.wait_for_timeout(6000)  # let the map tiles and charts finish rendering
        for file_name, heading in SHOTS:
            if heading:
                # .last skips the same text in the top navigation cards
                page.get_by_text(heading, exact=True).last.evaluate(
                    "e => e.closest('.card, div').scrollIntoView({block: 'start'})"
                )
                page.mouse.wheel(0, -30)
            page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT_DIR / file_name))
            print(f"saved {OUT_DIR / file_name}")
        browser.close()


if __name__ == "__main__":
    main()

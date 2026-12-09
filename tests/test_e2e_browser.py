"""Opt-in browser end-to-end check (Playwright + Chromium).

Committed so the repeated manual journey checks stop being throwaway scripts.
It runs the REAL backend against a throwaway ``AMR_DATA_DIR`` (the user's
``%APPDATA%`` profile is never touched) and drives the built SPA:

  * first-run states (setup banner, navigation, no page errors)
  * staging grid accessibility tree (roles, names, selected states)
  * keyboard path: region -> ArrowDown -> Space, Enter to edit, Escape back
  * no horizontal overflow at the 960px minimum window width

Skipped by default: it needs ``playwright`` + an installed Chromium and a
built ``frontend/dist``, and it launches a real browser (slow). Run with::

    AMR_E2E=1 python -m pytest tests/test_e2e_browser.py -q

Install once with ``pip install playwright && playwright install chromium``.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(
    os.environ.get("AMR_E2E") != "1" or not (ROOT / "frontend" / "dist" / "index.html").exists(),
    reason="opt-in browser test: set AMR_E2E=1 and build frontend/dist first",
)
playwright = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _http_json(base: str, path: str, method: str = "GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base}{path}", method=method, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read().decode("utf-8"))


def test_fresh_data_dir_browser_journey(tmp_path: Path):
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    media = tmp_path / "media"
    media.mkdir()
    sources = []
    for name in ("alpha.jpg", "beta.mp4", "gamma.jpg"):
        path = media / name
        path.write_bytes(b"\xff\xd8\xff\xe0fake")
        sources.append(str(path))

    env = {**os.environ, "AMR_DATA_DIR": str(tmp_path / "data")}
    log_path = tmp_path / "backend.log"
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(160):
                try:
                    _http_json(base, "/health")
                    break
                except Exception:
                    time.sleep(0.5)
            else:
                pytest.fail(f"backend did not start; see {log_path}")

            rows = [
                {
                    "original_name": Path(src).name,
                    "original_path": src,
                    "staged_name": f"staged_{Path(src).stem}",
                    "category": "clips",
                    "tags": ["demo"],
                    "summary": "e2e demo row",
                }
                for src in sources
            ]
            _http_json(base, "/api/staging", "PUT", rows)

            with playwright.sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                console_errors: list[str] = []
                page_errors: list[str] = []
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))
                try:
                    page.goto(f"{base}/", wait_until="networkidle")
                    assert page.title() == "AI Media Renamer"
                    home_text = page.inner_text("body").lower()
                    assert "set up ai" in home_text or "isn't set up" in home_text
                    assert page.locator("nav, aside").count() > 0

                    page.goto(f"{base}/staging", wait_until="networkidle")
                    page.wait_for_selector("table[role=grid]", timeout=20000)
                    assert page.locator("tbody tr[data-row-id]").count() == 3
                    assert page.get_attribute("table[role=grid]", "aria-rowcount") == "3"

                    cdp = page.context.new_cdp_session(page)
                    tree = cdp.send("Accessibility.getFullAXTree")
                    nodes = [n for n in tree["nodes"] if not n.get("ignored")]

                    def by_role(role):
                        return [n for n in nodes if n.get("role", {}).get("value") == role]

                    assert len(by_role("grid")) == 1
                    assert len(by_role("row")) >= 4  # 3 assets + header row
                    assert len(by_role("gridcell")) >= 15
                    assert any(
                        n.get("name", {}).get("value") == "Staged assets table"
                        for n in by_role("region")
                    )

                    page.eval_on_selector("div[role=region]", "el => el.focus()")
                    page.keyboard.press("ArrowDown")
                    assert page.evaluate(
                        "() => document.activeElement?.getAttribute('data-row-id')"
                    )
                    page.keyboard.press("Space")
                    page.keyboard.press("ArrowDown")
                    page.keyboard.press("Space")
                    assert page.locator("tbody tr[aria-selected=true]").count() == 2

                    page.keyboard.press("Enter")
                    assert page.evaluate(
                        "() => document.activeElement?.tagName"
                    ) == "INPUT"
                    page.keyboard.press("Escape")
                    assert page.evaluate(
                        "() => document.activeElement?.getAttribute('data-row-id')"
                    )

                    page.set_viewport_size({"width": 960, "height": 800})
                    page.wait_for_timeout(300)
                    assert not page.evaluate(
                        "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                    )
                    assert console_errors == []
                    assert page_errors == []
                finally:
                    browser.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

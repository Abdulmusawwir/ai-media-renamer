"""Opt-in colour-contrast audit of the built SPA (Playwright + Chromium).

Runs the REAL backend against a throwaway ``AMR_DATA_DIR`` (the user's
``%APPDATA%`` profile is never touched), opens every page in Chromium at
1440px, and walks every visible text node. For each node it computes the
effective foreground colour (including inherited opacity), the nearest
opaque background colour (compositing semi-transparent layers), and the
WCAG 2.x contrast ratio. Results are grouped by (foreground, background,
role, size class) and ranked worst-first; AA failures are:

  * 4.5:1 for normal text
  * 3:1 for large text (>= 24px, or >= 18.66px when bold)

Exit code is non-zero when any group fails AA. Groups measured over a
gradient/background-image are marked ``approx`` (the flat colour under the
gradient is used); ``--allow-approximate`` keeps the run green when only
those uncertain groups fail, so a known false measurement can be reviewed
instead of silently dropped.

Skipped by default. Run with::

    AMR_E2E=1 python scripts/contrast_audit.py

Needs ``playwright`` + an installed Chromium and a built ``frontend/dist``::

    pip install playwright && playwright install chromium
    cd frontend && npm run build
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("/", "/analysis", "/staging", "/commit", "/sessions", "/models", "/settings")
VIEWPORT = {"width": 1440, "height": 900}
AA_NORMAL = 4.5
AA_LARGE = 3.0

# Collected in the page: one record per visible text node.
COLLECT_JS = r"""
() => {
  const parseColor = (value) => {
    const m = /rgba?\(([^)]+)\)/.exec(value || "");
    if (!m) return null;
    const parts = m[1].split(/[ ,\/]+/).filter((p) => p.length).map(Number);
    if (parts.length < 3 || parts.some((n) => Number.isNaN(n))) return null;
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const over = (top, bottom) => {
    const a = top.a + bottom.a * (1 - top.a);
    if (a === 0) return { r: 0, g: 0, b: 0, a: 0 };
    return {
      r: Math.round((top.r * top.a + bottom.r * bottom.a * (1 - top.a)) / a),
      g: Math.round((top.g * top.a + bottom.g * bottom.a * (1 - top.a)) / a),
      b: Math.round((top.b * top.a + bottom.b * bottom.a * (1 - top.a)) / a),
      a,
    };
  };
  const hex = (c) => "#" + [c.r, c.g, c.b].map((n) => n.toString(16).padStart(2, "0")).join("");
  const luminance = (c) => {
    const lin = (v) => {
      v /= 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  };
  const contrast = (a, b) => {
    const la = luminance(a);
    const lb = luminance(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const selectorOf = (el) => {
    const bits = [];
    let node = el;
    for (let depth = 0; node && node.nodeType === 1 && depth < 2; depth += 1) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        bits.unshift(part + "#" + node.id);
        break;
      }
      const classes = Array.from(node.classList).slice(0, 3);
      if (classes.length) part += "." + classes.join(".");
      bits.unshift(part);
      node = node.parentElement;
    }
    return bits.join(" > ");
  };
  const roleOf = (el) => {
    const explicit = el.getAttribute("role");
    if (explicit) return explicit;
    if (el.closest("button, [role=button]")) return "button";
    if (el.closest("a")) return "link";
    if (/^h[1-6]$/.test(el.tagName.toLowerCase())) return "heading";
    if (el.closest("th")) return "table-header";
    if (el.closest("td")) return "table-cell";
    if (el.closest("label")) return "label";
    if (el.closest("nav, aside")) return "nav";
    if (el.closest("input, select, textarea")) return "input";
    if (el.closest("code, pre")) return "code";
    return "text";
  };
  const opacityOf = (el) => {
    let opacity = 1;
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      opacity *= Number(getComputedStyle(node).opacity);
    }
    return opacity;
  };
  // Nearest opaque background, compositing semi-transparent layers on the way up.
  const backgroundOf = (el) => {
    const layers = [];
    let gradient = false;
    let image = false;
    let opaque = false;
    let node = el;
    while (node && node.nodeType === 1) {
      const style = getComputedStyle(node);
      if (style.backgroundImage && style.backgroundImage !== "none") {
        if (/url\(/.test(style.backgroundImage)) image = true;
        else gradient = true;
      }
      const bg = parseColor(style.backgroundColor);
      if (bg && bg.a > 0) layers.push(bg);
      if (bg && bg.a >= 0.999) {
        opaque = true;
        break;
      }
      node = node.parentElement;
    }
    // Canvas default is white when nothing opaque is found.
    let result = opaque ? layers.pop() : { r: 255, g: 255, b: 255, a: 1 };
    for (let i = layers.length - 1; i >= 0; i -= 1) result = over(layers[i], result);
    return { color: result, gradient, image, fallback: !opaque };
  };
  const isVisible = (el, text) => {
    if (el.closest("script, style, noscript, template")) return false;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility !== "visible") return false;
    if (opacityOf(el) < 0.05) return false;
    const range = document.createRange();
    range.selectNodeContents(text);
    const rects = Array.from(range.getClientRects()).filter((r) => r.width > 1 && r.height > 1);
    return rects.length > 0;
  };

  const records = [];
  let hidden = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    const value = (text.textContent || "").replace(/\s+/g, " ").trim();
    if (!value) continue;
    const el = text.parentElement;
    if (!el || !isVisible(el, text)) {
      hidden += 1;
      continue;
    }
    const style = getComputedStyle(el);
    const bg = backgroundOf(el);
    const opacity = opacityOf(el);
    let fg = parseColor(style.color);
    if (!fg) continue;
    fg = { ...fg, a: fg.a * opacity };
    const painted = fg.a >= 0.999 ? fg : over(fg, bg.color);
    const size = parseFloat(style.fontSize) || 16;
    const weight = Number(style.fontWeight) || 400;
    records.push({
      text: value.slice(0, 80),
      selector: selectorOf(el),
      role: roleOf(el),
      fg: hex(painted),
      bg: hex(bg.color),
      ratio: Math.round(contrast(painted, bg.color) * 100) / 100,
      large: size >= 24 || (size >= 18.66 && weight >= 700),
      gradient: bg.gradient,
      image: bg.image,
      fallback: bg.fallback,
      disabled: Boolean(el.closest("[disabled], [aria-disabled=true], fieldset[disabled]")),
      decorative: Boolean(el.closest("[aria-hidden=true]")),
    });
  }
  return { records, hidden };
}
"""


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


def _wait_for_backend(base: str, log_path: Path, timeout: float = 80.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            _http_json(base, "/health")
            return
        except Exception:
            time.sleep(0.5)
    tail = ""
    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    except OSError:
        pass
    raise SystemExit(f"backend did not start; see {log_path}\n{tail}")


def _seed_data(base: str, media: Path) -> None:
    """Stage a few rows (and one session) so tables/badges are audited too."""
    media.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in ("alpha.jpg", "beta.mp4", "gamma.pdf"):
        path = media / name
        path.write_bytes(b"\xff\xd8\xff\xe0fake")
        rows.append(
            {
                "original_name": name,
                "original_path": str(path),
                "staged_name": f"staged_{Path(name).stem}",
                "category": "clips",
                "tags": ["demo"],
                "summary": "contrast audit demo row",
            }
        )
    _http_json(base, "/api/staging", "PUT", rows)
    try:
        _http_json(base, "/api/sessions", "POST", {"settings": {}})
    except Exception:
        pass  # a session is nice-to-have coverage, never a reason to fail the audit


def _group(records: list[dict]) -> dict:
    groups: dict[tuple, dict] = {}
    for record in records:
        key = (record["fg"], record["bg"], record["role"], record["large"])
        group = groups.get(key)
        if group is None:
            group = groups[key] = {
                "fg": record["fg"],
                "bg": record["bg"],
                "role": record["role"],
                "large": record["large"],
                "ratio": record["ratio"],
                "count": 0,
                "examples": [],
                "sample": record["text"],
                "gradient": False,
                "image": False,
                "fallback": False,
                "disabled": True,
                "decorative": True,
            }
        group["count"] += 1
        group["ratio"] = min(group["ratio"], record["ratio"])
        if record["selector"] not in group["examples"] and len(group["examples"]) < 3:
            group["examples"].append(record["selector"])
        group["gradient"] = group["gradient"] or record["gradient"]
        group["image"] = group["image"] or record["image"]
        group["fallback"] = group["fallback"] or record["fallback"]
        group["disabled"] = group["disabled"] and record["disabled"]
        group["decorative"] = group["decorative"] and record["decorative"]
    return groups


def _report(pages: list[dict], allow_approximate: bool) -> int:
    records = [record for page in pages for record in page["records"]]
    groups = _group(records)
    failures = []
    for group in groups.values():
        threshold = AA_LARGE if group["large"] else AA_NORMAL
        if group["ratio"] < threshold:
            failures.append(group)
    failures.sort(key=lambda g: g["ratio"])

    print(f"Contrast audit: {len(pages)} pages at {VIEWPORT['width']}px, {len(records)} text nodes")
    for page in pages:
        print(
            f"  {page['path']:<12} {len(page['records']):>5} nodes   "
            f"hidden/skipped: {page['hidden']:>4}   body chars: {page['chars']}"
        )
    print(f"\n{len(records)} text nodes in {len(groups)} groups (foreground / background / role / size).")

    if not failures:
        print("All groups meet WCAG AA (4.5:1 normal, 3:1 large).")
        return 0

    # WCAG 1.4.3 exempts text in inactive controls and pure decoration.
    exempt = [g for g in failures if g["disabled"] or g["decorative"]]
    failing = [g for g in failures if g not in exempt]
    approximate = [g for g in failing if g["gradient"] or g["image"] or g["fallback"]]
    definite = [g for g in failing if g not in approximate]

    print(
        f"{len(failures)} group(s) below AA: {len(definite)} definite, "
        f"{len(approximate)} approximate, {len(exempt)} exempt (inactive/decorative).\n"
    )
    for index, group in enumerate(failures, 1):
        size = "large" if group["large"] else "normal"
        flags = []
        if group["gradient"]:
            flags.append("gradient bg")
        if group["image"]:
            flags.append("image bg")
        if group["fallback"]:
            flags.append("no opaque bg")
        if group["disabled"]:
            flags.append("disabled")
        if group["decorative"]:
            flags.append("aria-hidden")
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        print(
            f"{index:>3}. {group['ratio']:>5.2f}:1  {group['fg']} on {group['bg']}  "
            f"role={group['role']} {size}  x{group['count']}{suffix}"
        )
        print(f"      e.g. {group['examples'][0]}  (\"{group['sample']}\")")
        for example in group["examples"][1:]:
            print(f"           {example}")

    if not failing:
        print("\nOnly exempt groups remain: WCAG AA applies to no failure here.")
        return 0
    if allow_approximate and not definite:
        print("\n--allow-approximate: only approximate groups fail; exiting 0.")
        return 0
    return 1


def main() -> int:
    # Sample text can contain unicode (arrows, emoji); never crash the report on a
    # legacy Windows console code page.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if os.environ.get("AMR_E2E") != "1":
        print("Skipped: opt-in contrast audit. Set AMR_E2E=1 to run it.")
        return 0
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        print("frontend/dist is missing. Build it first: cd frontend && npm run build")
        return 2
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright is not installed. Run: pip install playwright && playwright install chromium")
        return 2

    allow_approximate = "--allow-approximate" in sys.argv[1:]
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="amr-contrast-") as tmp:
        tmp_path = Path(tmp)
        env = {**os.environ, "AMR_DATA_DIR": str(tmp_path / "data")}
        # Keep the run hermetic: never inherit the developer's auth/desktop gates.
        for key in ("AMR_AUTH_ENABLED", "AMR_DESKTOP_TOKEN"):
            env.pop(key, None)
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
                _wait_for_backend(base, log_path)
                _seed_data(base, tmp_path / "media")
                pages = []
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    page = browser.new_page(viewport=VIEWPORT)
                    console_errors: list[str] = []
                    page.on(
                        "console",
                        lambda m: console_errors.append(m.text) if m.type == "error" else None,
                    )
                    try:
                        for path in PAGES:
                            page.goto(f"{base}{path}", wait_until="networkidle", timeout=30000)
                            page.evaluate("document.fonts.ready.then(() => true)")
                            page.wait_for_timeout(250)
                            result = page.evaluate(COLLECT_JS)
                            pages.append(
                                {
                                    "path": path,
                                    "records": result["records"],
                                    "hidden": result["hidden"],
                                    "chars": len(page.inner_text("body")),
                                }
                            )
                    finally:
                        browser.close()
                if console_errors:
                    print(f"Console errors during the run ({len(console_errors)}):")
                    for message in console_errors[:10]:
                        print(f"  - {message}")
                    print()
                return _report(pages, allow_approximate)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())

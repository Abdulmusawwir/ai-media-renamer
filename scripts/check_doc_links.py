"""Fail CI when documentation drifts from the codebase.

Checks, with no network access:
- every relative markdown link and heading anchor in tracked .md/.txt
  files resolves (GitHub slug rules);
- every flag in ``python cli.py --help`` is documented in the README_TECH
  CLI Reference section (and vice versa, apart from ``--help`` itself);
- every top-level and second-level ``config.json`` key is mentioned in
  README_TECH.md.

Exit code 0 when everything passes, 1 with a list of failures otherwise.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
SKIP_SCHEMES = ("http://", "https://", "mailto:", "data:")


def tracked_docs() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "*.md", "*.txt"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        names = [line for line in out.splitlines() if line and line != "requirements.txt"]
        if names:
            return [ROOT / name for name in names]
    except (OSError, subprocess.SubprocessError):
        pass
    found = set(ROOT.glob("*.md")) | set(ROOT.glob("*.txt"))
    found |= set((ROOT / "docs").rglob("*.md")) if (ROOT / "docs").exists() else set()
    found |= set((ROOT / ".github").rglob("*.md")) if (ROOT / ".github").exists() else set()
    return sorted(found)


def github_slugs(text: str) -> set[str]:
    slugs: set[str] = set()
    seen: dict[str, int] = {}
    for match in re.finditer(r"^#{1,6}\s+(.+?)\s*$", text, re.MULTILINE):
        heading = re.sub(r"</?[^>]+>", "", match.group(1)).strip().lower()
        slug = re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", heading))
        if slug in seen:
            seen[slug] += 1
            slug = f"{slug}-{seen[slug]}"
        else:
            seen[slug] = 0
        slugs.add(slug)
    return slugs


def check_links(docs: list[Path]) -> tuple[list[str], int]:
    failures: list[str] = []
    checked = 0
    slug_cache: dict[Path, set[str]] = {}

    def slugs_for(path: Path) -> set[str]:
        if path not in slug_cache:
            slug_cache[path] = github_slugs(path.read_text(encoding="utf-8", errors="replace"))
        return slug_cache[path]

    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        own_slugs = slugs_for(doc)
        links = re.findall(r"\]\(([^)]+)\)", text) + re.findall(r'(?:src|href)="([^"]+)"', text)
        for raw in links:
            link = raw.strip().strip("<>")
            if link.startswith(SKIP_SCHEMES):
                continue
            checked += 1
            shown = doc.relative_to(ROOT)
            if link.startswith("#"):
                if link[1:] and unquote(link[1:]) not in own_slugs:
                    failures.append(f"{shown}: broken anchor {link}")
                continue
            path_part, _, anchor = link.partition("#")
            target = (doc.parent / unquote(path_part))
            if not target.exists():
                failures.append(f"{shown}: broken link {link}")
            elif anchor and target.suffix == ".md" and unquote(anchor) not in slugs_for(target):
                failures.append(f"{shown}: broken anchor {link}")
    return failures, checked


def check_cli_flags(tech_text: str) -> list[str]:
    help_run = subprocess.run(
        [sys.executable, "cli.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    help_flags = set(re.findall(r"--[a-z][a-z-]+", help_run.stdout))
    section = re.search(r"## CLI Reference(.*?)(\n## |\Z)", tech_text, re.DOTALL)
    tech_flags = set(re.findall(r"--[a-z][a-z-]+", section.group(1))) if section else set()
    failures = []
    for flag in sorted(help_flags - tech_flags - {"--help"}):
        failures.append(f"README_TECH.md: CLI flag {flag} from cli.py --help is not documented")
    for flag in sorted(tech_flags - help_flags):
        failures.append(f"README_TECH.md: documented CLI flag {flag} does not exist in cli.py --help")
    return failures, len(help_flags)


def check_config_keys(tech_text: str) -> tuple[list[str], int]:
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    keys = set(config.keys())
    for parent, value in config.items():
        if isinstance(value, dict):
            keys.update(f"{parent}.{child}" for child in value)
    failures = [
        f"README_TECH.md: config key {key} is not mentioned anywhere"
        for key in sorted(keys)
        if key.split(".")[0] not in tech_text and key not in tech_text
    ]
    return failures, len(keys)


def main() -> int:
    docs = tracked_docs()
    tech_text = (ROOT / "README_TECH.md").read_text(encoding="utf-8")

    link_failures, link_count = check_links(docs)
    flag_failures, flag_count = check_cli_flags(tech_text)
    config_failures, key_count = check_config_keys(tech_text)
    failures = link_failures + flag_failures + config_failures

    if failures:
        print(f"Documentation check FAILED with {len(failures)} problem(s):")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(
        f"Documentation check passed: {len(docs)} files, {link_count} links, "
        f"{flag_count} CLI flags, {key_count} config keys."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

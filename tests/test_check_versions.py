import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_versions.py"
# The repo's own version: reading it keeps these tests valid across releases.
CURRENT = "v" + (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def run(tag, latest_json=None, cwd=None):
    cmd = [sys.executable, str(SCRIPT), "--tag", tag]
    if latest_json is not None:
        cmd += ["--latest-json", str(latest_json)]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd or ROOT)


def test_versions_match():
    # Every version-bearing file agrees with VERSION.
    result = run(CURRENT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_version_mismatch_reported():
    result = run("v9.9.9")
    assert result.returncode != 0
    assert "VERSION" in result.stdout or "VERSION" in result.stderr


def test_latest_json_validates():
    tmp = ROOT / "tests" / "_lj.json"
    data = {
        "version": CURRENT.lstrip("v"),
        "url": "https://example.com/x.nsis.zip",
        "signature": "abc",
        "platforms": {"windows-x86_64": {"url": "u", "signature": "s"}},
    }
    tmp.write_text(json.dumps(data), encoding="utf-8")
    try:
        result = run(CURRENT, latest_json=tmp)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        tmp.unlink(missing_ok=True)


def test_latest_json_accepts_the_v2_platform_shape():
    """tauri-action publishes url/signature only under platforms."""
    tmp = ROOT / "tests" / "_lj_v2.json"
    data = {
        "version": CURRENT.lstrip("v"),
        "pub_date": "2026-12-19T10:59:32Z",
        "platforms": {
            "windows-x86_64": {
                "signature": "sig",
                "url": "https://example.com/x.exe",
            }
        },
    }
    tmp.write_text(json.dumps(data), encoding="utf-8")
    try:
        result = run(CURRENT, latest_json=tmp)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        tmp.unlink(missing_ok=True)


def test_latest_json_without_any_artifact_is_reported():
    tmp = ROOT / "tests" / "_lj_empty.json"
    tmp.write_text(json.dumps({"version": CURRENT.lstrip("v")}), encoding="utf-8")
    try:
        result = run(CURRENT, latest_json=tmp)
        assert result.returncode != 0
        assert "signature" in result.stdout or "signature" in result.stderr
    finally:
        tmp.unlink(missing_ok=True)


def test_latest_json_mismatch_reported():
    tmp = ROOT / "tests" / "_lj2.json"
    data = {"version": "1.0.0", "url": "u", "signature": "s"}
    tmp.write_text(json.dumps(data), encoding="utf-8")
    try:
        result = run("v2.2.6", latest_json=tmp)
        assert result.returncode != 0
    finally:
        tmp.unlink(missing_ok=True)

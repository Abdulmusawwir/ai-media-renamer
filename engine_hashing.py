"""Asset hashing and duplicate detection.

Leaf module of the engine package split. Nothing here reads engine module
globals: extension sets, platform flags and the binary/duration helpers the
hash builders need are passed in as explicit parameters, so the ``engine``
facade can keep supplying the current values at call time (``reload_config()``
rebinds them there).

Re-exported from the engine facade so existing callers and tests keep working.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any


def compute_asset_hash(
    file_path: str | Path,
    *,
    video_extensions: Collection[str],
    image_extensions: Collection[str],
    audio_extensions: Collection[str],
    document_extensions: Collection[str],
    resolve_binary_path: Callable[[str], str | None],
    get_video_duration: Callable[[str | Path], float],
    extract_text_from_file: Callable[[Path], str | None],
    no_window: int = 0,
) -> str | None:
    """Compute hash for an asset. For images/videos, returns perceptual hash (pHash).
    For documents, returns SHA-256 of content. Returns None on failure.

    Extension sets and helpers are supplied by the caller so this module never
    reads rebindable engine globals.
    """
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix in video_extensions:
        try:
            import imagehash as _ih
        except ImportError:
            return None
        h = _compute_video_hash(
            path,
            _ih,
            get_video_duration=get_video_duration,
            no_window=no_window,
        )
        return f"phash:{h}" if h else None

    if suffix in image_extensions:
        try:
            import imagehash as _ih
        except ImportError:
            return None
        h = _compute_image_hash(path, _ih, None, no_window=no_window)
        return f"phash:{h}" if h else None

    if suffix in audio_extensions:
        return _compute_audio_hash(
            path,
            resolve_binary_path=resolve_binary_path,
            no_window=no_window,
        )

    if suffix in document_extensions:
        return _compute_document_hash(
            path,
            extract_text_from_file=extract_text_from_file,
        )

    return None


def _compute_document_hash(
    path: Path,
    *,
    extract_text_from_file: Callable[[Path], str | None],
) -> str | None:
    """Compute SHA-256 hash for a document file.
    For text-based files under 1MB, hashes extracted text for finer dedup.
    For larger or binary files, hashes raw bytes."""
    try:
        text_suffixes = {'.txt', '.md', '.rtf'}
        if path.suffix.lower() in text_suffixes and path.stat().st_size <= 1_048_576:
            text = extract_text_from_file(path)
            if text:
                return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
        return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    except Exception:
        return None


def _compute_audio_hash(
    path: Path,
    *,
    resolve_binary_path: Callable[[str], str | None],
    no_window: int = 0,
) -> str | None:
    """Compute Chromaprint fingerprint for an audio file.

    Uses fpcalc (bundled or system) to generate a perceptual audio fingerprint.
    Returns 'chromaprint:{fingerprint_hex}:{duration}' or None on failure.
    """
    try:
        fpcalc = resolve_binary_path("fpcalc")
        if not fpcalc:
            return None
        cmd = [fpcalc, "-json", str(path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=no_window)
        if proc.returncode != 0:
            return None
        import json as _json
        data = _json.loads(proc.stdout)
        fp = data.get("fingerprint")
        dur = data.get("duration", 0)
        if not fp:
            return None
        return f"chromaprint:{','.join(map(str, fp))}:{dur}"
    except Exception:
        return None


def _compute_image_hash(
    path: Path,
    imagehash: Any,
    pil_image: Any,
    *,
    no_window: int = 0,
) -> str | None:
    """Hash a single image file."""
    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(path),
        '-vf', 'scale=256:256:force_original_aspect_ratio=decrease',
        '-frames:v', '1', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, creationflags=no_window)
        if proc.returncode != 0 or not proc.stdout:
            return None
        import io

        from PIL import Image
        img = Image.open(io.BytesIO(proc.stdout))
        return str(imagehash.phash(img))
    except Exception:
        return None


def _compute_video_hash(
    path: Path,
    imagehash: Any,
    *,
    get_video_duration: Callable[[str | Path], float],
    no_window: int = 0,
) -> str | None:
    """Extract midpoint frame from video and compute pHash."""
    duration = get_video_duration(path)
    mid = max(1.0, duration * 0.5)
    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-ss', str(mid),
        '-i', str(path),
        '-vframes', '1',
        '-vf', 'scale=256:256:force_original_aspect_ratio=decrease',
        '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, creationflags=no_window)
        if proc.returncode != 0 or not proc.stdout:
            return None
        import io

        from PIL import Image
        img = Image.open(io.BytesIO(proc.stdout))
        return str(imagehash.phash(img))
    except Exception:
        return None


def find_duplicates(
    staged_assets: list[dict[str, Any]],
    threshold: int = 10,
    *,
    hash_fn: Callable[[str | Path], str | None],
) -> list[dict[str, Any]]:
    """Compare all staged assets pairwise. Returns list of duplicate pairs.
    threshold: Hamming distance threshold for pHash (0-64). Lower = stricter match.
    Default 10 means ~84% similarity required. For SHA-256, exact match only.
    For Chromaprint, uses a similarity threshold of 0.85.

    ``hash_fn`` is supplied by the caller (the engine facade passes its own
    ``compute_asset_hash`` wrapper) so monkeypatching stays effective.
    """
    try:
        import imagehash as _ih
    except ImportError:
        _ih = None

    raw_hashes: dict[int, str] = {}
    for i, asset in enumerate(staged_assets):
        h = hash_fn(asset["original_path"])
        if h:
            raw_hashes[i] = h

    phash_entries: dict[int, Any] = {}
    sha256_entries: dict[int, str] = {}
    chromaprint_entries: dict[int, str] = {}

    for idx, h in raw_hashes.items():
        if h.startswith("phash:") and _ih is not None:
            try:
                phash_entries[idx] = _ih.hex_to_hash(h[6:])
            except Exception:
                pass
        elif h.startswith("sha256:"):
            sha256_entries[idx] = h[7:]
        elif h.startswith("chromaprint:"):
            chromaprint_entries[idx] = h

    duplicates: list[dict[str, Any]] = []

    phash_indices = sorted(phash_entries.keys())
    for i in range(len(phash_indices)):
        for j in range(i + 1, len(phash_indices)):
            idx_a, idx_b = phash_indices[i], phash_indices[j]
            dist = phash_entries[idx_a] - phash_entries[idx_b]
            if dist <= threshold:
                confidence = max(0, round((1 - dist / 64) * 100))
                duplicates.append({
                    "index_a": idx_a,
                    "index_b": idx_b,
                    "name_a": staged_assets[idx_a]["original_name"],
                    "name_b": staged_assets[idx_b]["original_name"],
                    "hash_type": "phash",
                    "distance": dist,
                    "confidence": confidence,
                })

    sha256_indices = sorted(sha256_entries.keys())
    for i in range(len(sha256_indices)):
        for j in range(i + 1, len(sha256_indices)):
            idx_a, idx_b = sha256_indices[i], sha256_indices[j]
            if sha256_entries[idx_a] == sha256_entries[idx_b]:
                duplicates.append({
                    "index_a": idx_a,
                    "index_b": idx_b,
                    "name_a": staged_assets[idx_a]["original_name"],
                    "name_b": staged_assets[idx_b]["original_name"],
                    "hash_type": "sha256",
                    "distance": 0,
                    "confidence": 100,
                })

    chromaprint_indices = sorted(chromaprint_entries.keys())
    for i in range(len(chromaprint_indices)):
        for j in range(i + 1, len(chromaprint_indices)):
            idx_a, idx_b = chromaprint_indices[i], chromaprint_indices[j]
            sim = _chromaprint_similarity(
                chromaprint_entries[idx_a], chromaprint_entries[idx_b]
            )
            if sim >= 0.85:
                duplicates.append({
                    "index_a": idx_a,
                    "index_b": idx_b,
                    "name_a": staged_assets[idx_a]["original_name"],
                    "name_b": staged_assets[idx_b]["original_name"],
                    "hash_type": "chromaprint",
                    "distance": 0,
                    "confidence": round(sim * 100),
                })

    return duplicates


def _chromaprint_similarity(fp_a: str, fp_b: str) -> float:
    """Compute similarity between two Chromaprint fingerprints.

    Both strings have format 'chromaprint:<ints>:<duration>'.
    Returns 0.0-1.0 similarity score. 0.0 = completely different, 1.0 = identical.
    """
    try:
        _, ints_a, _ = fp_a.split(":", 2)
        _, ints_b, _ = fp_b.split(":", 2)
        a = list(map(int, ints_a.split(",")))
        b = list(map(int, ints_b.split(",")))
        if not a or not b:
            return 0.0
        min_len = min(len(a), len(b))
        if min_len == 0:
            return 0.0
        matches = sum(1 for k in range(min_len) if a[k] == b[k])
        return matches / min_len
    except Exception:
        return 0.0

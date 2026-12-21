from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import requests

import engine_commit as _engine_commit
import engine_gguf as _engine_gguf
import engine_hashing as _engine_hashing
import engine_naming as _engine_naming
import engine_providers as _engine_providers
import engine_sessions as _engine_sessions
import engine_text as _engine_text
import engine_undo as _engine_undo

# HEIC/HEIF stills are only readable through Pillow when the optional
# pillow-heif plugin is installed (FFmpeg builds often lack a HEIC decoder).
# Registered once at import time; without the plugin the FFmpeg path and the
# format-aware failure message are used unchanged.
try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:
    pass

# The provider leaf owns the openai import; re-exported so ``engine.openai``
# callers and tests (@patch("engine.openai.OpenAI")) keep working.
openai = _engine_providers.openai

# Facade re-exports of the extracted modules, so engine.* callers and tests
# keep working unchanged.
gguf_model_info = _engine_gguf.gguf_model_info
read_gguf_metadata = _engine_gguf.read_gguf_metadata
_template_date = _engine_naming._template_date
apply_case_style = _engine_naming.apply_case_style
apply_naming_template = _engine_naming.apply_naming_template
colour_conflict = _engine_naming.colour_conflict
detect_dominant_colour = _engine_naming.detect_dominant_colour
dominant_colours = _engine_naming.dominant_colours
normalize_category = _engine_naming.normalize_category
normalize_tags = _engine_naming.normalize_tags
preview_is_flat = _engine_naming.preview_is_flat
sanitize_name = _engine_naming.sanitize_name
strip_category_words = _engine_naming.strip_category_words
truncate_filename = _engine_naming.truncate_filename
_TEXT_EXTRACTORS = _engine_text._TEXT_EXTRACTORS
_decode_text_bytes = _engine_text._decode_text_bytes
_strip_rtf_control_words = _engine_text._strip_rtf_control_words
extract_text_csv = _engine_text.extract_text_csv
extract_text_docx = _engine_text.extract_text_docx
extract_text_from_file = _engine_text.extract_text_from_file
extract_text_pdf = _engine_text.extract_text_pdf
extract_text_plain = _engine_text.extract_text_plain
extract_text_pptx = _engine_text.extract_text_pptx
extract_text_xlsx = _engine_text.extract_text_xlsx

VERSION = "2.2.7"


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# -----------------------------------------------------------------------------
# 0. HELPER: resolve worker count
# -----------------------------------------------------------------------------

def _resolve_workers(cfg_value: int | float | None) -> int:
    """Resolve worker count from config value, falling back to CPU count.

    Args:
        cfg_value: Configured worker count from config, or None/0 for auto.

    Returns:
        Positive integer worker count.
    """
    if isinstance(cfg_value, int) and cfg_value > 0:
        return cfg_value
    return os.cpu_count() or 4

# -----------------------------------------------------------------------------
# 0b. PATHS, DATA ROOT & CONFIG SEEDING
# -----------------------------------------------------------------------------

def is_frozen() -> bool:
    """Return True when running from a PyInstaller-frozen executable."""
    return bool(getattr(sys, "frozen", False))


BASE_DIR = Path(sys._MEIPASS) if is_frozen() else Path(__file__).parent
BUNDLE_DIR = Path(sys._MEIPASS) if is_frozen() else BASE_DIR


def _has_data_dir_override() -> bool:
    """Return True when ``AMR_DATA_DIR`` explicitly redirects the data root."""
    return bool(os.environ.get("AMR_DATA_DIR"))


def resolve_data_dir() -> Path:
    """Return the writable application data root for the current mode."""
    override = os.environ.get("AMR_DATA_DIR")
    if override:
        return Path(override).expanduser()
    roaming = os.environ.get("APPDATA")
    if roaming:
        return Path(roaming) / "ai-media-renamer"
    return Path.home() / "AppData" / "Roaming" / "ai-media-renamer"


APP_DATA_DIR = resolve_data_dir()
USER_DATA_DIR = APP_DATA_DIR


def resolve_config_path() -> Path:
    """Return the active config path: data root when frozen/overridden, else repo."""
    if is_frozen() or _has_data_dir_override():
        return APP_DATA_DIR / "config.json"
    return BASE_DIR / "config.json"


CONFIG_PATH = resolve_config_path()


def _resolve_log_dir(cfg: dict[str, Any]) -> Path:
    """Resolve ``logging.directory`` against the mode's writable root."""
    raw = Path(cfg.get('logging', {}).get('directory', 'logs'))
    if raw.is_absolute():
        return raw
    if is_frozen() or _has_data_dir_override():
        return APP_DATA_DIR / raw
    return BASE_DIR / raw


def _copy_json_if_valid(src: Path, dst: Path) -> bool:
    """Copy ``src`` to ``dst`` only when ``src`` exists, differs, and parses as JSON."""
    try:
        if src == dst or not src.exists():
            return False
        json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    try:
        shutil.copy2(src, dst)
    except OSError:
        return False
    return True


def _seed_config_if_missing() -> None:
    """Create ``CONFIG_PATH`` on first frozen/override run.

    A legacy portable config next to the executable or ``engine.py`` wins so
    existing users keep their settings; otherwise the bundled default is used.
    """
    if not (is_frozen() or _has_data_dir_override()):
        return
    if CONFIG_PATH.exists():
        return
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    legacy_candidates = [
        Path(sys.executable).parent / "config.json",
        BASE_DIR / "config.json",
    ]
    for legacy in legacy_candidates:
        if _copy_json_if_valid(legacy, CONFIG_PATH):
            return
    _copy_json_if_valid(BUNDLE_DIR / "config.default.json", CONFIG_PATH)


_seed_config_if_missing()

# -----------------------------------------------------------------------------
# 1. CONFIGURATION & LOGGING
# -----------------------------------------------------------------------------

def load_config(config_path: str | Path | None = None, quiet: bool = False) -> dict[str, Any]:
    """Load configuration from JSON file with auto-recovery from default.

    Args:
        config_path: Absolute path, path relative to ``BASE_DIR``, or None to
            use the mode-resolved ``CONFIG_PATH``.
        quiet: When True, suppress recovery/unrecoverable prints (used at import
            time so importing engine never prints to stdout).

    Returns:
        Parsed configuration dictionary with normalized tuple fields.

    Raises:
        RuntimeError: If neither ``config_path`` nor the sibling
            ``config.default.json`` can be loaded. Replaces the old
            ``sys.exit`` so callers can defer handling.
    """
    if config_path is None:
        full_path = CONFIG_PATH
    else:
        candidate = Path(config_path)
        full_path = candidate if candidate.is_absolute() else BASE_DIR / candidate
    default_path = full_path.parent / "config.default.json"
    if config_path is None and not default_path.exists():
        bundled_default = BUNDLE_DIR / "config.default.json"
        if bundled_default.exists():
            default_path = bundled_default
    try:
        with open(full_path, encoding='utf-8') as f:
            cfg = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        if not quiet:
            print(f"Warning: config.json issue: {e}. Attempting auto-recovery from config.default.json...")
        try:
            import shutil
            shutil.copy2(default_path, full_path)
            with open(full_path, encoding='utf-8') as f:
                cfg = json.load(f)
            if not quiet:
                print("Auto-recovery successful: restored config.json from config.default.json")
        except Exception as recovery_err:
            if not quiet:
                print(f"Error: Auto-recovery failed: {recovery_err}")
                print("To fix: manually copy config.default.json to config.json, or run with --reset-config")
            raise RuntimeError(
                f"Unable to load or auto-recover config: {recovery_err}"
            ) from recovery_err

    cfg['video_extensions'] = tuple(cfg.get('video_extensions', ['.mp4', '.mov', '.avi', '.mkv', '.webm']))
    cfg['image_extensions'] = tuple(cfg.get('image_extensions', ['.jpg', '.jpeg', '.png', '.webp', '.gif']))
    cfg['audio_extensions'] = tuple(cfg.get('audio_extensions', [
        '.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a',
        '.wma', '.opus', '.aiff', '.alac', '.ape', '.wv',
    ]))
    cfg['document_extensions'] = tuple(cfg.get('document_extensions', [
        '.pdf', '.docx', '.txt', '.md', '.rtf',
        '.xlsx', '.csv', '.pptx',
    ]))
    cfg['allowed_categories'] = tuple(cfg.get('allowed_categories', []))
    return cfg


def restore_default_config() -> bool:
    """Overwrite the active config with the bundled default. Returns True on success."""
    default_path = BUNDLE_DIR / "config.default.json"
    if not default_path.exists():
        return False
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(default_path, CONFIG_PATH)
    return True


CONFIG_LOAD_ERROR: str | None = None


def _minimal_config() -> dict[str, Any]:
    """Return a minimal in-memory config so imports never crash on a bad config.

    Used only as a last-resort fallback when neither config.json nor
    config.default.json is loadable; the Config tab's health badge and the
    recovery UI surface ``CONFIG_LOAD_ERROR`` to the user.
    """
    return {
        "allowed_categories": [],
        "video_extensions": (),
        "image_extensions": (),
        "audio_extensions": (),
        "document_extensions": (),
        "model": {
            "name": "qwen2.5vl:7b",
            "text_model": "qwen2.5:3b",
            "temperature": 0.1,
            "num_ctx": 8192,
            "last_provider": "llamacpp",
            "providers": {},
        },
        "preview": {
            "image_max_edge": 384,
            "video_grid_scale": 300,
            "extraction_workers": 0,
        },
        "naming": {"case_style": "snake_case", "max_filename_chars": 0, "sort_folders": True},
        "naming_templates": {"default": "{topic}_{description}"},
        "logging": {"directory": "logs", "max_upload_size": 10737418240},
        "prompt_profiles": {"active": "general_balanced", "auto_route": True, "profiles": {}},
    }


try:
    config = load_config(quiet=True)
except RuntimeError as exc:
    CONFIG_LOAD_ERROR = str(exc)
    config = _minimal_config()

ALLOWED_CATEGORIES = config['allowed_categories']


def get_active_profile() -> str:
    """Return the name of the currently active prompt profile."""
    return config.get('prompt_profiles', {}).get('active', 'general_balanced')


def get_profile_categories(profile_name: str) -> tuple[str, ...]:
    """Return the allowed categories for ``profile_name``.

    Falls back to the global ``ALLOWED_CATEGORIES`` when the profile lists none.
    """
    profile = config.get('prompt_profiles', {}).get('profiles', {}).get(profile_name, {})
    cats = profile.get('allowed_categories', [])
    return tuple(cats) if cats else ALLOWED_CATEGORIES


def get_profile_prompt(profile_name: str) -> str:
    """Return ``profile_name``'s prompt with its categories expanded into it."""
    profile = config.get('prompt_profiles', {}).get('profiles', {}).get(profile_name, {})
    raw = profile.get('prompt', '')
    cats = get_profile_categories(profile_name)
    cat_str = "\n".join(f'   - "{c}"' for c in cats)

    # The category list is expanded in exactly one place: the constraint below.
    # Keeping it dynamic means the full per-profile list is always sent, and a
    # profile prompt can never drift into a stale, incomplete static copy.
    constraint = (
        f"\n\nIMPORTANT — ALLOWED CATEGORIES (use ONLY these, never invent new ones):\n{cat_str}"
    )
    return raw + constraint


def get_active_categories() -> tuple[str, ...]:
    """Return the allowed categories for the active prompt profile."""
    return get_profile_categories(get_active_profile())


# Shared naming rules for profiles that name visual media. Defined once here
# instead of being repeated (and drifting) across every profile prompt.
FILENAME_STYLE_BLOCK = """

When several images are given, they are frames from the SAME short clip at different
moments: describe what happens across them instead of treating each as a separate subject.

FILENAME STYLE (applies to new_filename):
- Never repeat the chosen category's words (no "abstract_art_", "particles_", "fire_smoke_" prefixes).
- No generic suffixes or filler ("fx", "vfx", "effect", "animation", "background",
  "media_asset", "asset", "archive") unless that is the actual subject.
- Do not name the background or the medium ("black_background", "white_background")
  unless the background is the subject; overlays sit on black by nature.
- Use only nouns and shapes the image actually shows: no "sphere" for a flat splatter,
  no "crystal" for a bubble, no "fireball" for smoke.
- Use the real hue words (pink, cyan, magenta, orange, teal, violet, crimson)
  instead of defaulting to red or blue: pink is not red, cyan is not blue,
  orange is not yellow.
- Keep the same colour fidelity in overall_visual_summary.
- Keep 3-6 keywords in snake_case with no spaces; these rules refine the style above,
  never override a profile's own instructions.
- Use lowercase ASCII letters, digits and underscores only: no spaces, no #, :, ?, /, \\,
  quotes, and no non-ASCII characters.
- Keep new_filename at most 60 characters. If it is longer, drop the least important
  word or shorten one - never cut a word in half.
- Name a place only when it is clearly identifiable; otherwise describe it neutrally.
- When almost nothing is visible, name the one thing that is there, never an invented object.
- Put the main subject first, then qualifiers (subject_qualifier_qualifier).
- When several objects share the frame, name the subject the scene is about, not merely the largest or brightest object.
- Drop index numbers and timestamps unless the number is the subject ("24", "2024").

TOPIC AND DESCRIPTION (applies to topic, description and new_filename):
- topic is the single most salient subject; description adds context the topic does not
  already say; never repeat the same words in topic, description and new_filename.

TAGS (applies to tags):
- At most 8 tags, lowercase, no duplicates, never the chosen category's words.
- No generic filler ("abstract", "background", "video", "clip", "image").
- Prefer concrete words (subject, colour, motion, mood, material), and let tags
  complement the filename instead of repeating it.

EXAMPLES (bad -> good; keep the real subject and hue):
- abstract_art_neon_concentric_rings -> neon_pink_ring
- smoke_explosion_fireball -> white_smoke_ring
- abstract_red_particles_sphere -> red_bokeh_splatter
- white_wings_black_background -> white_feather_wings
- particles_dust_falling_rain -> falling_white_streaks"""

# Common overlay subjects mapped to the existing taxonomy, so a model picks the
# closest category instead of stretching one (wings are not "geometric").
CATEGORY_HINT_BLOCK = """

CATEGORY HINTS (pick the closest allowed category; never invent one):
- Plain shapes, grids, lines, polygons, concentric patterns → geometric_elements.
- Figurative emblems, crests, mascots, angel wings, magic circles, glowing energy
  or lightning arcs → abstract_art.
- Logos, brand marks, badges and their reveal animations → logo_stings.
- Icon glyphs, sticker-style symbols, emoji-like graphics → animated_icons.
- Fire, flames, smoke, explosions, sparks → fire_smoke_explosions.
- Electric arcs, lightning, plasma and energy waves → abstract_art, never fire_smoke_explosions.
- Floating dust, sand, glitter, snow, bokeh specks, particle fields → particles_dust.
- Light leaks, lens flares, bloom, soft bokeh → light_leaks_bokeh.
- Water, splashes, drips, liquid blobs → water_liquid_splashes.
- Digital distortion, scanlines, RGB tearing, glitch bursts → glitch_vfx.

CONFUSABLE NEIGHBOURS:
- geometric_elements vs animated_icons vs abstract_art: plotted shapes and grids ->
  geometric_elements; a glyph or sticker-style symbol -> animated_icons; an emblem, crest or glow -> abstract_art.
- particles_dust vs light_leaks_bokeh: discrete specks and grains ->
  particles_dust; a soft glow, flare or out-of-focus light -> light_leaks_bokeh.
- fire_smoke_explosions vs particles_dust: a flame, plume or blast with a source ->
  fire_smoke_explosions; scattered specks without one -> particles_dust.
- background_plates vs abstract_art: a usable backdrop, texture or gradient ->
  background_plates; a standalone emblem or artwork -> abstract_art.
- logo_stings vs text_overlays: a brand mark or its reveal -> logo_stings;
  readable words or captions -> text_overlays.

SELF-CHECK before replying - fix any "no" first: is suggested_category exactly one item
from the allowed list? does new_filename repeat none of its words? is every noun in it visible?"""

# Text-only naming profiles (documents, spreadsheets, audio) have no image
# content, so the visual filename rules would only add noise to their prompts.
TEXT_ONLY_PROFILES = frozenset({"document_naming", "spreadsheet_naming", "audio_naming"})

# Shared rule for text-only profiles: source text may be in any language (an
# Urdu voice note, an Arabic document), but the staged name and summary are English.
TEXT_STYLE_BLOCK = """

LANGUAGE - Write the filename and the summary in English even when the text or transcript is
  in another language. Keep proper nouns (people, places, book titles) as they are written."""


def get_active_prompt() -> str:
    """Return the active prompt text with categories expanded into the template.

    Media profiles also get the shared :data:`FILENAME_STYLE_BLOCK` and
    :data:`CATEGORY_HINT_BLOCK` appended; text-only profiles (documents,
    spreadsheets, audio) get :data:`TEXT_STYLE_BLOCK` instead.
    """
    profile = get_active_profile()
    prompt = get_profile_prompt(profile)
    if profile not in TEXT_ONLY_PROFILES:
        prompt += FILENAME_STYLE_BLOCK
        prompt += CATEGORY_HINT_BLOCK
    else:
        prompt += TEXT_STYLE_BLOCK
    return prompt


def prompt_fingerprint() -> str:
    """Short stable hash of the active prompt, logged once at run start.

    Two runs that share a fingerprint used the same prompt text; changing a
    profile prompt or a shared block changes it, so a bad name can be traced
    back to the prompt that produced it.
    """
    return hashlib.sha1(get_active_prompt().encode("utf-8")).hexdigest()[:8]


def set_active_profile(name: str) -> None:
    """Set the active prompt profile by name and persist to config.

    Args:
        name: Profile key to activate.
    """
    profiles = config.get('prompt_profiles', {}).get('profiles', {})
    if name in profiles:
        config['prompt_profiles']['active'] = name
        save_config()


@contextmanager
def profile_scope(name: str):
    """Temporarily change the active profile in memory, without saving config.

    Used for per-asset auto-routing: the active profile is restored on exit so a
    mixed batch can analyze each asset with its own profile.

    Args:
        name: Profile key to activate for the duration of the block.
    """
    profiles = config.get('prompt_profiles', {}).get('profiles', {})
    previous = get_active_profile()
    if name in profiles:
        config['prompt_profiles']['active'] = name
    try:
        yield name if name in profiles else previous
    finally:
        config['prompt_profiles']['active'] = previous


def get_profile_labels() -> dict[str, str]:
    """Return a mapping of profile keys to their display labels."""
    profiles = config.get('prompt_profiles', {}).get('profiles', {})
    return {k: v.get('label', k) for k, v in profiles.items()}


PROMPT_PROFILES = get_profile_labels()

VIDEO_EXTENSIONS = config['video_extensions']
IMAGE_EXTENSIONS = config['image_extensions']
AUDIO_EXTENSIONS = config.get('audio_extensions', (
    '.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a',
    '.wma', '.opus', '.aiff', '.alac', '.ape', '.wv',
))
MODEL_NAME = config['model']['name']
TEXT_MODEL_NAME = config['model'].get('text_model', 'qwen2.5:3b')
# Directly constructed providers live in engine_providers; keep their text
# model default in sync with the configured value.
_engine_providers.set_default_text_model(TEXT_MODEL_NAME)
MODEL_TEMPERATURE = config['model']['temperature']
MODEL_NUM_CTX = config['model']['num_ctx']
IMAGE_PREVIEW_MAX_EDGE = config['preview']['image_max_edge']
VIDEO_GRID_SCALE = config['preview']['video_grid_scale']
EXTRACTION_WORKERS = _resolve_workers(config['preview'].get('extraction_workers', 0))
# Frames sent to the vision model per video (1-5) are resolved lazily:
# ``preview.video_frames`` absent or 0 means "auto" (hardware-derived, see
# ``suggested_video_frames``), an explicit 1-5 is the user's choice. One frame
# cannot cover motion: an overlay visible for 0.2 s is blank in most frames.

DEFAULT_CASE_STYLE = config.get('naming', {}).get('case_style', 'title_case')
DEFAULT_MAX_FILENAME_CHARS = config.get('naming', {}).get('max_filename_chars', 0)
DEFAULT_SORT_FOLDERS = config.get('naming', {}).get('sort_folders', True)

CURRENT_PROVIDER = config.get('model', {}).get('last_provider', 'llamacpp')

NAMED_TEMPLATES = config.get('naming_templates', {
    "default": "{topic}_{description}",
    "short": "{topic}_{description}",
    "editorial": "{date}_{topic}"
})
DEFAULT_TEMPLATE_STRING = NAMED_TEMPLATES.get("default", "{topic}_{description}")

LOG_DIR = _resolve_log_dir(config)
LOG_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_SIZE = int(config['logging'].get('max_upload_size', 10737418240))
# Bounded log growth (README_TECH: 5 MB x 3 backups) so a long-running
# install cannot fill the disk with JSONL logs.
LOG_MAX_BYTES = 5_000_000
LOG_BACKUP_COUNT = 3


def save_config() -> None:
    """Persist the current in-memory config dict to config.json atomically.

    Writes to a temp file in the same directory and ``os.replace``s it over
    config.json so a crash mid-write can never leave a truncated/corrupt
    config that breaks the next import.
    """
    global config
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CONFIG_PATH.with_suffix(".json.tmp")
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, CONFIG_PATH)
    except OSError:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def reload_config() -> None:
    """Reload config from disk and refresh all module-level globals.

    On a load failure the previously-loaded config stays in place and the
    error is recorded in ``CONFIG_LOAD_ERROR`` for the UI to surface.
    """
    global config, ALLOWED_CATEGORIES, VIDEO_EXTENSIONS, IMAGE_EXTENSIONS, AUDIO_EXTENSIONS
    global MODEL_NAME, TEXT_MODEL_NAME, MODEL_TEMPERATURE, MODEL_NUM_CTX
    global EXTRACTION_WORKERS, DEFAULT_CASE_STYLE, DEFAULT_MAX_FILENAME_CHARS
    global DEFAULT_SORT_FOLDERS
    global NAMED_TEMPLATES, DEFAULT_TEMPLATE_STRING, PROMPT_PROFILES, CURRENT_PROVIDER
    global IMAGE_PREVIEW_MAX_EDGE, VIDEO_GRID_SCALE, DOCUMENT_EXTENSIONS, CONFIG_LOAD_ERROR
    global LOG_DIR
    try:
        config = load_config(quiet=True)
        CONFIG_LOAD_ERROR = None
    except RuntimeError as exc:
        CONFIG_LOAD_ERROR = str(exc)
        return
    ALLOWED_CATEGORIES = config['allowed_categories']
    VIDEO_EXTENSIONS = config['video_extensions']
    IMAGE_EXTENSIONS = config['image_extensions']
    AUDIO_EXTENSIONS = config['audio_extensions']
    DOCUMENT_EXTENSIONS = config.get('document_extensions', [
        '.pdf', '.docx', '.txt', '.md', '.rtf',
        '.xlsx', '.csv', '.pptx',
    ])
    MODEL_NAME = config['model']['name']
    TEXT_MODEL_NAME = config['model'].get('text_model', 'qwen2.5:3b')
    _engine_providers.set_default_text_model(TEXT_MODEL_NAME)
    MODEL_TEMPERATURE = config['model']['temperature']
    MODEL_NUM_CTX = config['model']['num_ctx']
    IMAGE_PREVIEW_MAX_EDGE = config['preview']['image_max_edge']
    VIDEO_GRID_SCALE = config['preview']['video_grid_scale']
    EXTRACTION_WORKERS = _resolve_workers(config['preview'].get('extraction_workers', 0))
    DEFAULT_CASE_STYLE = config.get('naming', {}).get('case_style', 'title_case')
    DEFAULT_MAX_FILENAME_CHARS = config.get('naming', {}).get('max_filename_chars', 0)
    DEFAULT_SORT_FOLDERS = config.get('naming', {}).get('sort_folders', True)
    NAMED_TEMPLATES = config.get('naming_templates', {
        "default": "{topic}_{description}",
        "short": "{topic}_{description}",
        "editorial": "{date}_{topic}"
    })
    DEFAULT_TEMPLATE_STRING = NAMED_TEMPLATES.get("default", "{topic}_{description}")
    PROMPT_PROFILES = get_profile_labels()
    LOG_DIR = _resolve_log_dir(config)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
CURRENT_PROVIDER = config.get('model', {}).get('last_provider', 'llamacpp')

# -----------------------------------------------------------------------------
# 1b. SETUP / ONBOARDING (use-case → one-time dependency matrix)
# -----------------------------------------------------------------------------


# Use-case keys map to the external tools + model kinds they require. Kept in
# engine.py so both bootstrap.py (setup wizard) and the server (env checks) share
# a single source of truth.
SETUP_USE_CASES: dict[str, dict[str, Any]] = {
    "videos": {
        "label": "Videos",
        "desc": "MP4, MOV, MKV, AVI \u2014 scene analysis with audio-track context",
        "needs": {"ffmpeg", "exiftool", "vision_model", "whisper"},
    },
    "photos": {
        "label": "Photos",
        "desc": "JPG, PNG, WEBP, GIF \u2014 visual analysis and tagging",
        "needs": {"ffmpeg", "exiftool", "vision_model"},
    },
    "documents": {
        "label": "Documents",
        "desc": "PDF, DOCX, TXT, MD, RTF \u2014 content-based renaming",
        "needs": {"text_model"},
    },
    "spreadsheets": {
        "label": "Spreadsheets",
        "desc": "XLSX, CSV \u2014 data-aware renaming",
        "needs": {"text_model"},
    },
    "audio": {
        "label": "Audio",
        "desc": "MP3, WAV, FLAC \u2014 transcription + content renaming",
        "needs": {"exiftool", "text_model", "whisper"},
    },
}

SETUP_DEPENDENCIES: dict[str, dict[str, Any]] = {
    "llamacpp": {
        "label": "llama.cpp runtime",
        "desc": "Runs your AI models locally \u2014 required for every use case.",
        "always": True,
    },
    "ffmpeg": {
        "label": "FFmpeg",
        "desc": "Extracts video frames and downscales images.",
    },
    "exiftool": {
        "label": "ExifTool",
        "desc": "Writes metadata tags (needed for PDF metadata too).",
    },
    "vision_model": {
        "label": "Vision AI model",
        "desc": "Analyzes video frames and photos.",
    },
    "text_model": {
        "label": "Text AI model",
        "desc": "Analyzes documents, spreadsheets, and transcripts.",
    },
    "whisper": {
        "label": "Whisper (speech-to-text)",
        "desc": "Transcribes audio tracks and audio files.",
    },
}

# GGUF models downloaded by the setup wizard for the llama.cpp runtime. These
# are raw model files served by llama-server; a vision entry carries an mmproj
# (vision-projector) companion file and ALSO handles text-only prompts, so a
# profile needing both vision and text only downloads the vision GGUF.
LLAMACPP_GGUF_CATALOG: list[dict[str, Any]] = [
    {
        "name": "qwen2.5vl:7b", "kind": "vision", "label": "Qwen 2 VL 7B (Q4_K_M)",
        "size": "5.4 GB", "size_gb": 5.4, "quality": "Best", "speed": "Moderate",
        "desc": "Vision + text in one file. Best quality for structured JSON "
                "extraction and visual analysis.",
        "url": "https://huggingface.co/ggml-org/Qwen2-VL-7B-Instruct-GGUF/resolve/main/"
               "Qwen2-VL-7B-Instruct-Q4_K_M.gguf",
        "sha256": "cba46c253ee6d1bd4c322f5a620cf69d65d644086c12df8dba59ebeff0768501",
        "mmproj_url": "https://huggingface.co/ggml-org/Qwen2-VL-7B-Instruct-GGUF/resolve/main/"
                      "mmproj-Qwen2-VL-7B-Instruct-Q8_0.gguf",
        "mmproj_sha256": "97fbf5ee6c08b6fb34b9d589d2531d980714401b6150db6ee716fcf45b215bc4",
        "recommended_gpu": True,
    },
    {
        "name": "qwen2.5vl:2b", "kind": "vision", "label": "Qwen 2 VL 2B (Q4_K_M)",
        "size": "1.7 GB", "size_gb": 1.7, "quality": "Good", "speed": "Fast",
        "desc": "Lighter option \u2014 good quality, fast on CPU or low VRAM.",
        "url": "https://huggingface.co/ggml-org/Qwen2-VL-2B-Instruct-GGUF/resolve/main/"
               "Qwen2-VL-2B-Instruct-Q4_K_M.gguf",
        "sha256": "5745685d2e607a82a0696c1118e56a2a1ae0901da450fd9cd4f161c6b62867d7",
        "mmproj_url": "https://huggingface.co/ggml-org/Qwen2-VL-2B-Instruct-GGUF/resolve/main/"
                      "mmproj-Qwen2-VL-2B-Instruct-Q8_0.gguf",
        "mmproj_sha256": "a0ad91f00a7a80dcf84d719a61b00ee2e07b71794f4ee2dfa81a254621a8c418",
        "recommended_cpu": True,
    },
    {
        "name": "qwen2.5:3b", "kind": "text", "label": "Qwen 2.5 3B (Q4_K_M)",
        "size": "2.1 GB", "size_gb": 2.1, "quality": "Good", "speed": "Fast",
        "desc": "Text-only model \u2014 recommended for documents, spreadsheets "
                "and transcripts.",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/"
               "qwen2.5-3b-instruct-q4_k_m.gguf",
        "sha256": "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d",
        "mmproj_url": "",
        "mmproj_sha256": "",
        "recommended_cpu": True, "recommended_gpu": True,
    },
]


def use_cases_needs(profile: list[str]) -> set[str]:
    """Return the set of dependencies required for the given use cases."""
    needs: set[str] = set()
    for key in profile:
        needs |= SETUP_USE_CASES.get(key, {}).get("needs", set())
    return needs


def _has_gpu() -> bool:
    """Cheap GPU detection for setup recommendations (works before FFmpeg exists)."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5, creationflags=_NO_WINDOW,
        )
        if result.returncode == 0 and result.stdout.strip():
            return True
    except Exception:
        pass
    if sys.platform == "win32":
        import ctypes
        for dll in ("amdx64.dll", "atiadlxx.dll"):
            try:
                ctypes.windll.LoadLibrary(dll)
                return True
            except Exception:
                continue
    return False


def recommended_models(profile: list[str]) -> dict[str, str]:
    """Pick default vision/text models for a use-case profile + detected hardware.

    Returns:
        Dict with optional 'vision' and 'text' model names.
    """
    return recommended_llamacpp_models(profile)


def recommended_llamacpp_models(profile: list[str]) -> dict[str, str]:
    """Pick default GGUF vision/text models for the llama.cpp runtime.

    Returns:
        Dict with optional 'vision' and 'text' model names (from
        LLAMACPP_GGUF_CATALOG), chosen for the detected hardware.
    """
    needs = use_cases_needs(profile)
    has_gpu = _has_gpu()
    out: dict[str, str] = {}
    for kind in ("vision", "text"):
        if f"{kind}_model" not in needs:
            continue
        cands = [m for m in LLAMACPP_GGUF_CATALOG if m["kind"] == kind]
        if not cands:
            continue
        preferred = next(
            (m for m in cands if m.get("recommended_gpu" if has_gpu else "recommended_cpu")),
            None,
        )
        out[kind] = (preferred or cands[0])["name"]
    return out


# Whisper model sizes faster-whisper can load by name. Anything else is
# treated as a local path by faster-whisper, so an arbitrary string from config
# must never reach it: unknown values fall back to the default.
WHISPER_MODEL_SIZES = ("tiny", "base", "small", "medium", "large-v3")
DEFAULT_WHISPER_MODEL = "base"


def whisper_model_size(model_size: str | None = None) -> str:
    """Return a valid Whisper model size, from ``model_size`` or the config.

    Reads ``model.whisper_model`` at call time so ``reload_config()`` (and
    monkeypatching in tests) stays effective. An unset or unknown value falls
    back to :data:`DEFAULT_WHISPER_MODEL`.
    """
    if model_size is None:
        model_size = str(config.get("model", {}).get("whisper_model") or "")
    model_size = model_size.strip()
    return model_size if model_size in WHISPER_MODEL_SIZES else DEFAULT_WHISPER_MODEL


def pre_download_whisper(model_size: str | None = None) -> bool:
    """Pre-download a faster-whisper model so the first transcription is instant.

    Args:
        model_size: Whisper model size; defaults to the configured
            ``model.whisper_model`` so the pre-download fetches what
            transcription will actually load.
    """
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=f"Systran/faster-whisper-{whisper_model_size(model_size)}")
        return True
    except Exception:
        return False


def load_setup_profile() -> dict[str, Any]:
    """Load the persisted onboarding profile from user data (%APPDATA%)."""
    default: dict[str, Any] = {"onboarded": False, "profile": [], "setup_version": VERSION,
                               "runtime": ""}
    try:
        data = json.loads((USER_DATA_DIR / "setup.json").read_text(encoding="utf-8"))
        data.setdefault("onboarded", False)
        data.setdefault("profile", [])
        data.setdefault("setup_version", VERSION)
        data.setdefault("runtime", "")
        return data
    except Exception:
        return default


def save_setup_profile(profile: list[str] | None = None, onboarded: bool = True,
                       runtime: str | None = None) -> dict[str, Any]:
    """Persist the onboarding profile to user data so it survives EXE restarts.

    Args:
        profile: Use-case keys chosen in onboarding ('', to clear).
        onboarded: True once the questionnaire has been answered.
        runtime: Chosen local AI runtime ('llamacpp').
    """
    data = load_setup_profile()
    if profile is not None:
        data["profile"] = list(profile)
    data["onboarded"] = onboarded
    data["setup_version"] = VERSION
    if runtime is not None:
        data["runtime"] = runtime
    try:
        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        (USER_DATA_DIR / "setup.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass
    return data


def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure and return the application JSONL file logger.

    The file handler rotates at :data:`LOG_MAX_BYTES` keeping
    :data:`LOG_BACKUP_COUNT` backups, so logs stay bounded across long runs.

    Args:
        verbose: If True, set log level to DEBUG; otherwise INFO.

    Returns:
        Configured logger instance writing to the daily log file.
    """
    log_dir = LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"renamer_{datetime.datetime.now().astimezone().date().isoformat()}.jsonl"

    logger = logging.getLogger('video_renamer')
    # Close before dropping: an orphaned FileHandler keeps the file locked on
    # Windows and leaks a descriptor on every re-setup.
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding='utf-8',
        mode='a',
    )
    file_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.addHandler(file_handler)

    return logger


_SENSITIVE_VALUES: list[str] = []
_QUERY_KEY_RE = re.compile(r"(?i)([?&](?:key|api_key|apikey|token|password)=)([^&#\s]+)")


def register_secret(value: str | None) -> None:
    """Register a secret (e.g. an API key) so it is redacted from logs and errors.

    Kept in-memory only — never written to disk. Checked by :func:`_redact_sensitive`.
    """
    if value and value not in _SENSITIVE_VALUES:
        _SENSITIVE_VALUES.append(value)


def _redact_sensitive(text: str | None) -> str:
    """Return ``text`` with known secrets and ``key=`` query parameters masked."""
    if not text:
        return text or ""
    out = text
    for secret in _SENSITIVE_VALUES:
        if secret and secret in out:
            out = out.replace(secret, "[REDACTED]")
    out = _QUERY_KEY_RE.sub(r"\1[REDACTED]", out)
    return out


_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_\\/.-])(?:"
    r"[A-Za-z]:[\\/][^\s\"',;<>\[\]{}()|]*"
    r"|\\\\[^\\/]+(?:[\\/][^\s\"',;<>\[\]{}()|]*)+"
    r"|/[A-Za-z0-9_.-]+(?:/[^\s\"',;<>\[\]{}()|]*)+"
    r")"
)


def _redact_paths_in_text(text: str) -> str:
    """Replace absolute paths (Windows drive / UNC / POSIX) with ``[PATH]``."""
    return _ABS_PATH_RE.sub("[PATH]", text)


def _redact_recursive(value: Any) -> Any:
    """Recursively redact secret-looking strings inside a JSON-like structure."""
    if isinstance(value, dict):
        return {k: _redact_recursive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_recursive(v) for v in value]
    if isinstance(value, str):
        out = _redact_sensitive(value)
        if config.get("logging", {}).get("redact_paths", True):
            out = _redact_paths_in_text(out)
        return out
    return value


def log_event(
    logger: Any,
    level: str,
    event: str,
    file_name: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Write a structured JSON log entry.

    Args:
        logger: Logger instance to write to.
        level: Log level string ('DEBUG', 'INFO', 'WARNING', 'ERROR').
        event: Short event description.
        file_name: Optional name of the file being processed.
        details: Optional dictionary of additional context.
    """
    record = {
        "timestamp": datetime.datetime.now().astimezone().isoformat(),
        "level": level,
        "event": event,
        "file": _redact_recursive(file_name),
    }
    if details:
        record["details"] = _redact_recursive(details)
    msg = json.dumps(record)
    if level == "DEBUG":
        logger.debug(msg)
    elif level == "WARNING":
        logger.warning(msg)
    elif level == "ERROR":
        logger.error(msg)
    else:
        logger.info(msg)


# -----------------------------------------------------------------------------
# 2. EXIFTOOL PERSISTENT BACKGROUND PROCESS (stay_open)
# -----------------------------------------------------------------------------

class ExifToolSession:
    """Persistent (stay_open) ExifTool subprocess with timeout-protected reads.

    A background daemon thread drains stdout into a queue so read calls cannot
    block forever if ExifTool hangs or dies mid-session; every read is bounded
    by ``_timeout`` seconds and raises on a dead process.
    """

    def __init__(self) -> None:
        """Start a persistent ExifTool subprocess in stay_open mode.

        Raises:
            RuntimeError: If ExifTool is missing or cannot be started, so
                callers can surface a friendly error instead of exiting.
        """
        try:
            self.process = subprocess.Popen(
                ['exiftool', '-stay_open', 'True', '-@', '-'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', bufsize=1,
                creationflags=_NO_WINDOW,
            )
        except FileNotFoundError:
            raise RuntimeError("ExifTool is not installed or not in system PATH.") from None

        self._timeout: float = 60.0
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._reader = threading.Thread(target=self._read_loop, name="exiftool-reader", daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        """Drain ExifTool stdout into the queue until EOF."""
        try:
            for line in self.process.stdout:
                self._queue.put(line)
        except Exception:
            pass
        finally:
            self._queue.put(None)  # EOF sentinel

    def _read_until_ready(self) -> str:
        """Read one response (until the ``{ready}`` marker) with a timeout."""
        output = ""
        deadline = time.monotonic() + self._timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"ExifTool did not respond within {self._timeout:.0f}s")
            try:
                line = self._queue.get(timeout=remaining)
            except queue.Empty:
                continue
            if line is None:
                raise OSError("ExifTool process closed its output stream unexpectedly")
            if "{ready}" in line:
                return output
            output += line

    def execute(self, args: list[str]) -> str:
        """Send arguments to ExifTool and return the output.

        Args:
            args: List of ExifTool arguments (flags and file paths).

        Returns:
            Raw text output from ExifTool.
        """
        for arg in args:
            self.process.stdin.write(f"{arg}\n")
        self.process.stdin.write("-execute\n")
        self.process.stdin.flush()
        return self._read_until_ready()

    def execute_batch(self, all_args: list[list[str]]) -> list[str]:
        """Run each argument set as its own -execute block, one output each.

        Keeps the persistent process (no re-spawn per file) but sends one
        ``-execute`` per file so per-file ExifTool errors stay attributable.

        Args:
            all_args: List of argument lists, one per file. Each inner list
                      ends with the file path as the last element.

        Returns:
            List of ExifTool output strings, one per file argument set.
        """
        outputs: list[str] = []
        for file_args in all_args:
            for arg in file_args:
                self.process.stdin.write(f"{arg}\n")
            self.process.stdin.write("-execute\n")
            self.process.stdin.flush()
            outputs.append(self._read_until_ready())
        return outputs

    def close(self) -> None:
        """Shut down the persistent ExifTool subprocess."""
        if hasattr(self, 'process'):
            self.process.stdin.write("-stay_open\nFalse\n")
            self.process.stdin.flush()
            self.process.wait()


# -----------------------------------------------------------------------------
# 3. HARDWARE & CACHE MANAGERS
# -----------------------------------------------------------------------------

def detect_hw_accel() -> str | None:
    """Probe for available hardware-accelerated FFmpeg decoders.

    Returns:
        Hardware accelerator name ('cuda', 'qsv', 'amf') or None.
    """
    for hw in ['cuda', 'qsv', 'amf']:
        try:
            cmd = ['ffmpeg', '-hwaccel', hw, '-f', 'lavfi', '-i', 'color=c=black:s=16x16:d=1', '-f', 'null', '-']
            res = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
            if res.returncode == 0:
                return hw
        except Exception:
            pass
    return None


def is_already_processed(file_path: str | Path, exiftool_session: Any) -> bool:
    """Check if a file already has XMP Description metadata written.

    Args:
        file_path: Path to the media file.
        exiftool_session: Active ExifToolSession instance.

    Returns:
        True if the file already has a DC:Description tag.
    """
    output = exiftool_session.execute(["-XMP-dc:Description", "-json", str(file_path)])
    try:
        data = json.loads(output.strip())
        if isinstance(data, list) and len(data) > 0:
            return "XMP-dc:Description" in data[0]
    except (json.JSONDecodeError, TypeError, IndexError):
        pass
    return False


# -----------------------------------------------------------------------------
# 4. ZERO-I/O PIPELINE (MEMORY-BASED ASSET EXTRACTION)
# -----------------------------------------------------------------------------

def get_video_duration(video_path: str | Path) -> float:
    """Return the duration in seconds of a video file, with internal caching.

    Args:
        video_path: Path to the video file.

    Returns:
        Duration in seconds, defaulting to 10.0 on probe failure.
    """
    cache_key = str(video_path)
    if not hasattr(get_video_duration, '_cache'):
        get_video_duration._cache = {}
    if cache_key in get_video_duration._cache:
        return get_video_duration._cache[cache_key]
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
           '-of', 'default=noprint_wrappers=1:nokey=1', str(video_path)]
    try:
        output = subprocess.check_output(cmd, stderr=subprocess.STDOUT, creationflags=_NO_WINDOW).decode().strip()
        duration = float(output)
    except Exception:
        duration = 10.0
    get_video_duration._cache[cache_key] = duration
    return duration


_VIDEO_SAMPLE_FRACTIONS = (0.02, 0.15, 0.3, 0.5, 0.7, 0.85, 0.98)
_FRAME_SCORE_SIZE = "32:18"


def _frame_detail_score(video_path: str | Path, offset: float,
                        hw_accel: str | None = None) -> float:
    """Return how much visible detail the frame at ``offset`` has.

    Decodes one tiny grayscale frame and scores it by standard deviation plus
    a little mean brightness: a flat black (or flat white) frame scores near
    zero, while any content - a small overlay sparkle included - raises it.
    This is what a single midpoint frame cannot see.

    Args:
        video_path: Path to the video file.
        offset: Seek position in seconds.
        hw_accel: Hardware accelerator name or None for software decoding.

    Returns:
        A positive score, or 0.0 when the frame could not be read.
    """
    cmd = ['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error']
    if hw_accel:
        cmd.extend(['-hwaccel', hw_accel])
    cmd.extend([
        '-ss', f'{max(offset, 0.0):.3f}',
        '-i', str(video_path),
        '-vframes', '1',
        '-vf', f'scale={_FRAME_SCORE_SIZE},format=gray',
        '-f', 'rawvideo',
        '-'
    ])
    try:
        pixels = subprocess.run(
            cmd, capture_output=True, check=True, creationflags=_NO_WINDOW
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return 0.0
    if not pixels:
        return 0.0
    count = len(pixels)
    mean = sum(pixels) / count
    variance = sum((value - mean) ** 2 for value in pixels) / count
    return variance ** 0.5 + mean * 0.25


def _best_frame_offset(video_path: str | Path, hw_accel: str | None = None) -> float:
    """Pick the most informative timestamp for a video's single frame.

    The midpoint alone is a blind spot: an overlay that is blank exactly there
    (a sparkle that only appears at the start, a fade, a transition) would be
    described as "completely black". Sampling a few cheap low-resolution
    frames and keeping the most detailed one costs a handful of seeks and
    leaves the per-asset prompt unchanged.

    Args:
        video_path: Path to the video file.
        hw_accel: Hardware accelerator name or None for software decoding.

    Returns:
        Offset in seconds; the old midpoint when sampling finds nothing.
    """
    duration = get_video_duration(video_path)
    best_offset: float | None = None
    best_score = 0.0
    for fraction in _VIDEO_SAMPLE_FRACTIONS:
        offset = min(duration * fraction, max(duration - 0.1, 0.0))
        score = _frame_detail_score(video_path, offset, hw_accel)
        if score > best_score:
            best_offset, best_score = offset, score
    if best_offset is None:
        # Nothing readable (or every sample flat): keep the old midpoint.
        return max(1.0, duration * 0.5)
    return best_offset


def _extract_frame_at_offset_to_base64(video_path: str | Path, offset: float,
                                       hw_accel: str | None) -> str | None:
    """Extract one frame at ``offset`` seconds and return it as base64 JPEG.

    Args:
        video_path: Path to the video file.
        offset: Seek position in seconds.
        hw_accel: Hardware accelerator name or None for software decoding.

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    cmd = ['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error']
    if hw_accel:
        cmd.extend(['-hwaccel', hw_accel])

    cmd.extend([
        '-ss', str(offset),
        '-i', str(video_path),
        '-vframes', '1',
        '-vf', f"scale={VIDEO_GRID_SCALE}:-1",
        '-f', 'image2pipe',
        '-vcodec', 'mjpeg',
        '-'
    ])

    try:
        process = subprocess.run(cmd, capture_output=True, check=True, creationflags=_NO_WINDOW)
        return base64.b64encode(process.stdout).decode('utf-8')
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _extract_frame_to_base64(video_path: str | Path, hw_accel: str | None) -> str | None:
    """Extract the most informative frame of a video and return as base64 JPEG.

    Args:
        video_path: Path to the video file.
        hw_accel: Hardware accelerator name or None for software decoding.

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    offset = _best_frame_offset(video_path, hw_accel)
    return _extract_frame_at_offset_to_base64(video_path, offset, hw_accel)


def effective_video_frame_count() -> int:
    """Frames per video: the user's explicit 1-5 choice, else the hardware suggestion.

    ``preview.video_frames`` absent (never chosen) or 0 (the "Auto" sentinel
    saved by Settings) means auto; any other number is the user's choice and
    is clamped to the supported 1-5 range.
    """
    try:
        raw = config.get('preview', {}).get('video_frames')
    except AttributeError:  # a malformed config entry must not break a run
        raw = None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        return suggested_video_frames()
    return max(1, min(5, value))


def _clamp_video_frame_count(frame_count: int | None) -> int:
    """Clamp a requested per-video frame count to the supported 1-5 range."""
    if frame_count is None:
        return effective_video_frame_count()
    try:
        count = int(frame_count)
    except (TypeError, ValueError):
        return effective_video_frame_count()
    return max(1, min(5, count))


def _video_frame_offsets(video_path: str | Path, hw_accel: str | None = None,
                         frame_count: int | None = None) -> list[float]:
    """Pick ``frame_count`` timestamps from different parts of a video.

    The clip is split into equal windows and the existing detail scoring picks
    the best frame inside each window, so the frames show different moments
    instead of two adjacent samples of the same shot. Offsets are kept
    distinct (a duplicate is nudged forward) so a short clip still yields
    different seeks.

    Args:
        video_path: Path to the video file.
        hw_accel: Hardware accelerator name or None for software decoding.
        frame_count: Frames to pick; the configured value when omitted and
            always clamped to 1-5.

    Returns:
        One offset per requested frame, in playback order.
    """
    count = _clamp_video_frame_count(frame_count)
    if count <= 1:
        return [_best_frame_offset(video_path, hw_accel)]
    duration = get_video_duration(video_path)
    if duration <= 0:
        return [1.0 + index for index in range(count)]

    window = duration / count
    offsets: list[float] = []
    for index in range(count):
        start = index * window
        end = duration if index == count - 1 else (index + 1) * window
        best_offset: float | None = None
        best_score = 0.0
        for fraction in _VIDEO_SAMPLE_FRACTIONS:
            offset = min(start + (end - start) * fraction, max(end - 0.1, start))
            score = _frame_detail_score(video_path, offset, hw_accel)
            if score > best_score:
                best_offset, best_score = offset, score
        candidate = best_offset if best_offset is not None else (start + end) / 2
        # Distinct moments: nudge a candidate that collides with an earlier
        # window's pick (very short clips compress the windows together).
        for _ in range(100):
            if all(abs(candidate - previous) >= 0.05 for previous in offsets):
                break
            candidate = min(candidate + 0.05, max(duration - 0.001, 0.0))
        offsets.append(round(candidate, 3))
    return offsets


def process_video_to_base64_frames(video_path: str | Path, hw_accel: str | None,
                                   fallback_log: dict[str, bool] | None = None,
                                   frame_count: int | None = None) -> list[str]:
    """Extract up to N informative frames of a video as base64 JPEG strings.

    Same CPU fallback contract as :func:`process_video_to_base64`, applied to
    the whole window-selected set: if any hardware-decoded frame fails, the
    missing frames are retried with software decoding and the file is recorded
    in ``fallback_log``. The count is capped at 5 (``preview.video_frames``),
    so a batch never holds an unbounded number of full frames.

    Args:
        video_path: Path to the video file.
        hw_accel: Hardware accelerator name or None for software decoding.
        fallback_log: Optional dict; file names that needed CPU fallback are
            recorded here (name -> True).
        frame_count: Frames to extract; the configured value when omitted.

    Returns:
        Base64-encoded JPEG strings in playback order (empty on failure).
    """
    offsets = _video_frame_offsets(video_path, hw_accel, frame_count)
    frames = [_extract_frame_at_offset_to_base64(video_path, offset, hw_accel)
              for offset in offsets]
    if hw_accel and any(frame is None for frame in frames):
        if fallback_log is not None:
            fallback_log[Path(video_path).name] = True
        software = [_extract_frame_at_offset_to_base64(video_path, offset, None)
                    for offset in offsets]
        frames = [frame if frame is not None else fallback
                  for frame, fallback in zip(frames, software)]
    return [frame for frame in frames if frame]


def process_video_to_base64(video_path: str | Path, hw_accel: str | None,
                            fallback_log: dict[str, bool] | None = None) -> str | None:
    """Extract the midpoint frame of a video, falling back to CPU on failure.

    If hardware-accelerated decoding is requested but fails, retries the
    extraction with software decoding and records the file name in
    ``fallback_log`` so callers can notify the user about the degradation.

    Args:
        video_path: Path to the video file.
        hw_accel: Hardware accelerator name or None for software decoding.
        fallback_log: Optional dict; file names that needed CPU fallback are
            recorded here (name -> True).

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    if hw_accel:
        result = _extract_frame_to_base64(video_path, hw_accel)
        if result is not None:
            return result
        if fallback_log is not None:
            fallback_log[Path(video_path).name] = True
    return _extract_frame_to_base64(video_path, None)


def _pil_image_to_base64(image_path: str | Path, max_edge: int) -> str | None:
    """Decode a still image with Pillow as a fallback for FFmpeg.

    Covers formats this FFmpeg build cannot decode (HEIC/HEIF through the
    optional pillow-heif opener registered at import time). Never raises: a
    missing Pillow or an unreadable file simply returns None.

    Args:
        image_path: Path to the image file.
        max_edge: Maximum pixel dimension for the longest edge.

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        with Image.open(image_path) as image:
            converted = image.convert("RGB")
            converted.thumbnail((max_edge, max_edge))
            buffer = io.BytesIO()
            # ~FFmpeg's ``-q:v 3`` (mjpeg): visually near-lossless.
            converted.save(buffer, format="JPEG", quality=90)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")
    except Exception:
        return None


def process_image_to_base64(image_path: str | Path, max_edge: int = IMAGE_PREVIEW_MAX_EDGE) -> str | None:
    """Downscale an image and return as base64 JPEG.

    Tries FFmpeg first; when it cannot decode the file (a HEIC still on a build
    without a HEIC decoder, for example), falls back to Pillow.

    Args:
        image_path: Path to the image file.
        max_edge: Maximum pixel dimension for the longest edge.

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(image_path),
        '-vf', f"scale={max_edge}:{max_edge}:force_original_aspect_ratio=decrease",
        '-frames:v', '1',
        '-f', 'image2pipe',
        '-vcodec', 'mjpeg',
        '-q:v', '3',
        '-'
    ]
    try:
        process = subprocess.run(cmd, capture_output=True, check=True, creationflags=_NO_WINDOW)
        return base64.b64encode(process.stdout).decode('utf-8')
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return _pil_image_to_base64(image_path, max_edge)


def render_pdf_pages_to_base64(file_path: str | Path, max_pages: int = 2) -> list[str]:
    """Render the first pages of a PDF to base64 JPEGs.

    Used when a PDF has no usable text layer (a scan): the pages can then be
    read by a vision model instead of the almost empty extracted string.

    Args:
        file_path: Path to the PDF file.
        max_pages: Upper bound on the number of pages rendered.

    Returns:
        Base64-encoded JPEG strings, one per rendered page; [] on failure.
    """
    return _engine_text.render_pdf_pages_to_base64(
        Path(file_path), max_pages=max_pages, max_edge=IMAGE_PREVIEW_MAX_EDGE
    )


def process_asset_to_base64(file_path: Path, hw_accel: str | None,
                            fallback_log: dict[str, bool] | None = None) -> str | None:
    """Route a media file to the appropriate base64 encoder.

    Args:
        file_path: Path to the video or image file.
        hw_accel: Hardware accelerator name or None.
        fallback_log: Optional dict forwarded to ``process_video_to_base64``
            to record files that fell back to CPU decoding.

    Returns:
        Base64-encoded JPEG string, or None on failure.
    """
    if file_path.suffix.lower() in VIDEO_EXTENSIONS:
        return process_video_to_base64(file_path, hw_accel, fallback_log)
    return process_image_to_base64(file_path)


# -----------------------------------------------------------------------------
# 3c. AUDIO TRANSCRIPTION
# -----------------------------------------------------------------------------


def extract_audio_from_video(video_path: str | Path) -> Path | None:
    """Extract audio track from a video file using FFmpeg.

    Outputs 16kHz mono WAV suitable for Whisper transcription.

    Args:
        video_path: Path to the video file.

    Returns:
        Path to extracted WAV file, or None if no audio track or on error.
    """
    import tempfile
    video_path = Path(video_path)
    if not video_path.exists():
        return None
    fd, tmp_name = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    tmp = Path(tmp_name)
    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(video_path),
        '-vn', '-acodec', 'pcm_s16le', '-ar', '16000', '-ac', '1',
        str(tmp),
    ]
    try:
        subprocess.run(cmd, capture_output=True, check=True, creationflags=_NO_WINDOW)
        return tmp if tmp.exists() else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        if tmp.exists():
            tmp.unlink()
        return None


def _has_audio_track(video_path: str | Path) -> bool:
    """Check if a video file has an audio track via FFprobe.

    Args:
        video_path: Path to the video file.

    Returns:
        True if the video has at least one audio stream.
    """
    cmd = [
        'ffprobe', '-v', 'error',
        '-select_streams', 'a',
        '-show_entries', 'stream=index',
        '-of', 'csv=p=0',
        str(video_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
        return bool(result.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


_whisper_model_cache: dict[str, Any] = {}
_whisper_model_lock = threading.Lock()


def transcribe_audio(audio_path: str | Path, model_size: str | None = None) -> dict[str, Any]:
    """Transcribe an audio file using faster-whisper (local, no cloud).

    The model is lazily loaded and cached in memory for subsequent calls.

    Args:
        audio_path: Path to the audio file (WAV, MP3, etc.).
        model_size: Whisper model size — tiny (39MB), base (74MB),
                    small (244MB), medium (769MB), large-v3 (1.5GB). Defaults
                    to the configured ``model.whisper_model``; an unknown value
                    falls back to base.

    Returns:
        Dict with keys: text (str), language (str), duration (float).
        On error: text is empty and 'error' key is set.
    """
    audio_path = Path(audio_path)
    if not audio_path.exists():
        return {"text": "", "language": "", "duration": 0.0, "error": "File not found"}

    model_size = whisper_model_size(model_size)
    if model_size not in _whisper_model_cache:
        with _whisper_model_lock:
            if model_size not in _whisper_model_cache:
                try:
                    from faster_whisper import WhisperModel
                    _whisper_model_cache[model_size] = WhisperModel(model_size, device="cpu", compute_type="int8")
                except ImportError:
                    return {"text": "", "language": "", "duration": 0.0,
                            "error": "faster-whisper not installed. Run: pip install faster-whisper"}
                except Exception as exc:
                    return {"text": "", "language": "", "duration": 0.0,
                            "error": f"Failed to load whisper model: {exc}"}

    model = _whisper_model_cache[model_size]
    try:
        segments, info = model.transcribe(str(audio_path), beam_size=1)
        text_parts = [seg.text for seg in segments]
        return {
            "text": " ".join(text_parts).strip(),
            "language": info.language or "",
            "duration": info.duration or 0.0,
        }
    except Exception as exc:
        return {"text": "", "language": "", "duration": 0.0, "error": str(exc)}


# -----------------------------------------------------------------------------
# 4b. DOCUMENT TEXT EXTRACTION
# -----------------------------------------------------------------------------

DOCUMENT_EXTENSIONS = config.get('document_extensions', [
    '.pdf', '.docx', '.txt', '.md', '.rtf',
    '.xlsx', '.csv', '.pptx',
])

SPREADSHEET_EXTENSIONS = {'.xlsx', '.csv'}
PRESENTATION_EXTENSIONS = {'.pptx'}

# Asset kind -> prompt profile used when auto-routing is enabled. Visual assets
# (video/image) have no entry: they keep whichever profile the user selected.
AUTO_ROUTE_PROFILES = {
    'audio': 'audio_naming',
    'spreadsheet': 'spreadsheet_naming',
    'document': 'document_naming',
}


def auto_route_enabled() -> bool:
    """Return whether text assets are auto-routed to their type's profile."""
    return bool(config.get('prompt_profiles', {}).get('auto_route', True))


def asset_kind(path: str | Path) -> str:
    """Classify ``path`` as ``video``/``image``/``audio``/``spreadsheet``/``document``."""
    suffix = Path(path).suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return 'video'
    if suffix in IMAGE_EXTENSIONS:
        return 'image'
    if suffix in AUDIO_EXTENSIONS:
        return 'audio'
    if suffix in SPREADSHEET_EXTENSIONS:
        return 'spreadsheet'
    if suffix in DOCUMENT_EXTENSIONS:
        return 'document'
    return 'image'


# Formats that are commonly listed but need extra FFmpeg support (or a
# different container entirely). The message names the extension and says what
# to do instead of pretending the format always works.
_IMAGE_FORMAT_HINTS = {
    ".heic": "HEIC/HEIF needs an FFmpeg build with HEIF support; convert it to JPEG or PNG first",
    ".heif": "HEIC/HEIF needs an FFmpeg build with HEIF support; convert it to JPEG or PNG first",
    ".raw": "raw camera data is often not decodable; convert it to JPEG, PNG or TIFF first",
    ".tif": "some TIFF variants are unsupported; convert it to PNG or JPEG first",
    ".tiff": "some TIFF variants are unsupported; convert it to PNG or JPEG first",
}

# One probe per process: None = not checked yet. A build listing a decoder is
# not a promise that a given file decodes, so this only chooses the wording.
_HEIC_DECODER_CACHE: bool | None = None


def _heic_decoder_available() -> bool:
    """Return whether this FFmpeg build lists a HEIC/HEIF decoder.

    Cached for the process and never raises: a missing or broken FFmpeg just
    means the conservative "needs HEIF support" wording is used.
    """
    global _HEIC_DECODER_CACHE
    if _HEIC_DECODER_CACHE is not None:
        return _HEIC_DECODER_CACHE
    available = False
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-decoders"],
            capture_output=True, text=True, timeout=10,
            creationflags=_NO_WINDOW,
        )
        listing = f"{result.stdout or ''}\n{result.stderr or ''}".lower()
        available = bool(re.search(r"\b(heic|heif)\b", listing))
    except Exception:
        available = False
    _HEIC_DECODER_CACHE = available
    return available


def describe_extraction_failure(path: str | Path, kind: str) -> str:
    """Explain a failed extraction without claiming an unreadable format works.

    Args:
        path: The asset that failed.
        kind: Its ``asset_kind()`` (image/video/audio/...).

    Returns:
        A message naming the extension for images, with a conversion hint for
        known-tricky formats, or the generic message for everything else.
    """
    suffix = Path(path).suffix.lower()
    if kind != 'image':
        return "extraction failed"
    label = suffix or "image"
    if suffix in (".heic", ".heif"):
        if _heic_decoder_available():
            return (
                f"could not decode {label}: this file may be corrupt or use an "
                "unsupported variant; convert it to JPEG or PNG if it keeps failing"
            )
        return f"could not decode {label}: {_IMAGE_FORMAT_HINTS[suffix]}"
    hint = _IMAGE_FORMAT_HINTS.get(suffix)
    if hint:
        return f"could not decode {label}: {hint}"
    return f"could not decode {label} image"


def resolve_profile_for_path(
    path: str | Path,
    selected: str | None = None,
    auto_route: bool | None = None,
) -> str:
    """Pick the prompt profile to use for one asset.

    Visual assets keep ``selected`` (or the active profile). Text assets
    (audio/spreadsheet/document) are routed to their type-specific profile when
    auto-routing is on. Unknown/missing profiles fall back to the selection.

    Args:
        path: Asset path, used only for its extension.
        selected: Profile the user chose for this run; None means active.
        auto_route: Override for ``auto_route_enabled()``.

    Returns:
        A profile key that exists in ``config``.
    """
    profiles = config.get('prompt_profiles', {}).get('profiles', {})
    chosen = selected if selected in profiles else get_active_profile()
    if auto_route is None:
        auto_route = auto_route_enabled()
    if not auto_route:
        return chosen
    target = AUTO_ROUTE_PROFILES.get(asset_kind(path))
    if target in profiles:
        return target
    return chosen



# Text extraction lives in engine_text.py (re-exported at the top of
# this module so engine.* callers and tests keep working).


# -----------------------------------------------------------------------------
# 5. AI ENGINE & EXECUTION
# -----------------------------------------------------------------------------

# Naming helpers live in engine_naming.py (re-exported at the top of this
# module so engine.* callers and tests keep working).


def validate_category(raw_category: str | None) -> tuple[str, bool]:
    """Normalize and validate a category name against the active profile's list.

    The allowed list follows the active prompt profile's ``allowed_categories``
    (falling back to the global ``ALLOWED_CATEGORIES``), so a profile that
    restricts categories also restricts what the UI accepts here. The lookup
    happens at call time, so switching profiles applies immediately.

    Args:
        raw_category: User-provided category string (may be None or empty).

    Returns:
        A tuple of (normalized_category, was_invalid). was_invalid is True
        if the input fell back to 'uncategorized'.
    """
    return _engine_naming.validate_category(raw_category, allowed_categories=get_active_categories())


CASE_STYLE_OPTIONS = ["snake_case", "camelCase", "kebab-case", "pascal_case", "lowercase", "title_case"]

CASE_STYLE_LABELS = {
    "snake_case": "snake_case",
    "camelCase": "camelCase",
    "kebab-case": "kebab-case",
    "pascal_case": "PascalCase",
    "lowercase": "lowercase",
    "title_case": "Title Case",
}


# -----------------------------------------------------------------------------
# 5b. AI PROVIDERS (facade over engine_providers)
# -----------------------------------------------------------------------------

AIProvider = _engine_providers.AIProvider
OpenAIProvider = _engine_providers.OpenAIProvider
LlamaCppProvider = _engine_providers.LlamaCppProvider
AssetAnalysisResponse = _engine_providers.AssetAnalysisResponse
_parse_ai_response = _engine_providers._parse_ai_response
VISION_MODEL_PREFIXES = _engine_providers.VISION_MODEL_PREFIXES
_is_vision_model = _engine_providers._is_vision_model
LLAMACPP_DEFAULT_URL = _engine_providers.LLAMACPP_DEFAULT_URL
PROVIDER_REGISTRY = _engine_providers.PROVIDER_REGISTRY
register_provider = _engine_providers.register_provider
list_providers = _engine_providers.list_providers


def _llamacpp_base_url() -> str:
    """Return the OpenAI-compatible base URL for a local llama.cpp server.

    Thin facade wrapper: the ``model.llamacpp`` mapping is read at call time
    so ``reload_config()`` rebinding (and monkeypatching) stay effective.
    """
    return _engine_providers._llamacpp_base_url(config.get("model", {}).get("llamacpp", {}))


LLAMACPP_RUNTIME_PINNED: tuple[str, ...] = (
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    "b10327/llama-b10327-bin-win-cpu-x64.zip",
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    "b10326/llama-b10326-bin-win-cpu-x64.zip",
)


# Published SHA-256 digests (from the GitHub release pages) for every pinned
# runtime zip, so downloads are verifiable even when the GitHub API is down.
LLAMACPP_RUNTIME_PINNED_DIGESTS: dict[str, str] = {
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    "b10327/llama-b10327-bin-win-cpu-x64.zip":
        "c2781932f9af623c9498a12f002f667d2b668f65e0f19b4401e12b5fe9f860c3",
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    "b10326/llama-b10326-bin-win-cpu-x64.zip":
        "dabff645e0948feae41ee6c8e46f2c12dffee96b0cb050e850da7d6b3932f56d",
}


def _llamacpp_runtime_digests() -> dict[str, str]:
    """Return {download_url: sha256-hex} for every llama.cpp runtime candidate.

    The latest release's digest is read from the GitHub API ``digest`` field
    (published as ``sha256:<hex>``). Pinned fallbacks carry the verified
    digests from ``LLAMACPP_RUNTIME_PINNED_DIGESTS`` so setup can verify them
    even when the API is unreachable.

    Returns:
        Map of download URL to lowercase 64-char SHA-256 hex digest.
    """
    digests: dict[str, str] = {}
    try:
        resp = requests.get(
            "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest",
            timeout=10,
        )
        data = resp.json()
        tag = data.get("tag_name", "")
        for asset in data.get("assets", []):
            name = asset.get("name", "")
            if f"{tag}-bin" in name and "-win-cpu-x64" in name and name.endswith(".zip"):
                url = asset.get("browser_download_url", "")
                digest = asset.get("digest", "")
                if url and digest.startswith("sha256:"):
                    digests[url] = digest[len("sha256:"):].strip().lower()
                break
    except Exception:
        pass
    digests.update({k: v.lower() for k, v in LLAMACPP_RUNTIME_PINNED_DIGESTS.items()})
    return digests


def _llamacpp_runtime_urls() -> list[str]:
    """Return candidate download URLs for the llama.cpp Windows CPU runtime.

    Resolves the latest release from GitHub's API and prefers its win-cpu-x64
    zip (the SourceForge-style flexible approach mirrors ExifTool's resolver),
    with pinned release builds as fallbacks so setup never hardcodes a version
    that could go stale.

    Returns:
        List of candidate zip URLs, most-recent first.
    """
    urls: list[str] = []
    try:
        resp = requests.get(
            "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest",
            timeout=10,
        )
        data = resp.json()
        tag = data.get("tag_name", "")
        for asset in data.get("assets", []):
            name = asset.get("name", "")
            if f"{tag}-bin" in name and "-win-cpu-x64" in name and name.endswith(".zip"):
                download_url = asset.get("browser_download_url", "")
                if download_url:
                    urls.append(download_url)
    except Exception:
        pass
    urls.extend(url for url in LLAMACPP_RUNTIME_PINNED if url)
    return urls


def get_provider(name: str) -> AIProvider:
    """Instantiate and configure a registered provider by name.

    Thin facade wrapper: provider settings, the text model and the llama.cpp
    URL are read at call time so ``reload_config()`` rebinding (and
    monkeypatching) stay effective.

    Args:
        name: Provider identifier registered via register_provider.

    Returns:
        Configured AIProvider instance with API key and model set.

    Raises:
        ValueError: If name is not in the provider registry.
    """
    return _engine_providers.get_provider(
        name,
        provider_configs=config.get("model", {}).get("providers", {}),
        text_model=TEXT_MODEL_NAME,
        llamacpp_base_url=_llamacpp_base_url(),
        llamacpp_gguf_path=config.get("model", {}).get("llamacpp", {}).get("gguf_path", ""),
        llamacpp_vision=_llamacpp_vision_known(),
        request_timeout_s=config.get("model", {}).get("llamacpp", {}).get("request_timeout_s"),
        secret_registrar=register_secret,
    )


def _llamacpp_vision_known() -> bool | None:
    """Return whether the configured local model can read images.

    ``None`` when no model is configured (an external server may still serve a
    vision model), ``True`` when a projector is present or explicitly declared,
    and ``False`` for a known text-only model so image analysis fails with a
    clear message instead of a raw server error.
    """
    llamacpp = config.get("model", {}).get("llamacpp", {}) or {}
    if not str(llamacpp.get("gguf_path") or ""):
        return None
    if llamacpp.get("vision") is True:
        return True
    mmproj = str(llamacpp.get("mmproj_path") or "")
    return bool(mmproj) and Path(mmproj).exists()


def active_model_reads_images() -> bool:
    """Return whether the active local model can read images.

    The same signal as :func:`check_environment`'s ``active_vision``: a
    configured projector that exists on disk, or an explicit vision flag.
    ``False`` when nothing is configured, so callers keep their text-only path.
    """
    llamacpp = config.get("model", {}).get("llamacpp", {}) or {}
    mmproj = str(llamacpp.get("mmproj_path") or "")
    return bool((mmproj and Path(mmproj).exists()) or llamacpp.get("vision") is True)


def analyze_asset_with_ai(
    base64_img: str | list[str],
    verbose: bool = False,
    retry: bool = True,
    audio_transcription: str | None = None,
) -> dict[str, Any]:
    """Analyze an image (or several video frames) using the active AI provider.

    Thin facade wrapper: CURRENT_PROVIDER, the model name and the active prompt
    are read at call time so ``reload_config()`` rebinding (and monkeypatching)
    stay effective. ``get_provider`` is passed in so tests can monkeypatch it.

    Args:
        base64_img: Base64-encoded JPEG image data, or a list of frames that
            are sent together in one message.
        verbose: If True, include raw response in error details.
        retry: Unused, kept for API compatibility.
        audio_transcription: Optional audio transcription text to include in the prompt.

    Returns:
        Result dict with parsed data or error information.
    """
    return _engine_providers.analyze_asset_with_ai(
        base64_img,
        verbose=verbose,
        retry=retry,
        audio_transcription=audio_transcription,
        current_provider=CURRENT_PROVIDER,
        model_name=config["model"]["name"],
        active_prompt=get_active_prompt(),
        provider_factory=get_provider,
    )


def analyze_document_with_ai(text_content: str, verbose: bool = False) -> dict[str, Any]:
    """Analyze document text using the active AI provider.

    Thin facade wrapper: CURRENT_PROVIDER, the model names and the active
    prompt are read at call time so ``reload_config()`` rebinding (and
    monkeypatching) stay effective. ``get_provider`` is passed in so tests can
    monkeypatch it.

    Args:
        text_content: Extracted text from the document.
        verbose: If True, include raw response in error details.

    Returns:
        Result dict with parsed data or error information.
    """
    return _engine_providers.analyze_document_with_ai(
        text_content,
        verbose=verbose,
        current_provider=CURRENT_PROVIDER,
        model_name=config["model"]["name"],
        text_model=config["model"].get("text_model", TEXT_MODEL_NAME),
        active_prompt=get_active_prompt(),
        provider_factory=get_provider,
    )


def _format_ai_error(ai_result: dict[str, Any], verbose: bool = False) -> str:
    """Format an AI result error into a human-readable message string.

    Thin facade wrapper: secret redaction is supplied at call time.

    Args:
        ai_result: Result dict from an AI provider analyze() call.
        verbose: If True, append a snippet of the raw model response.

    Returns:
        Formatted error message string.
    """
    return _engine_providers._format_ai_error(
        ai_result, verbose=verbose, redact=_redact_sensitive)


# -----------------------------------------------------------------------------
# 5c. COMMIT PIPELINE
# -----------------------------------------------------------------------------

_write_docx_metadata = _engine_commit._write_docx_metadata
_write_xlsx_metadata = _engine_commit._write_xlsx_metadata
_write_document_metadata = _engine_commit._write_document_metadata
_sanitize_metadata_value = _engine_commit._sanitize_metadata_value
_safe_stem = _engine_commit._safe_stem
_remove_partial_copy = _engine_commit._remove_partial_copy
_commit_result = _engine_commit._commit_result
_exiftool_output_has_error = _engine_commit._exiftool_output_has_error


def _commit_move(
    old_path: Path,
    final_folder: Path,
    base_stem: str,
    suffix: str,
    skip_rename: bool,
) -> Path:
    """Facade wrapper: the actual move/copy gets the long-path adapter."""
    return _engine_commit._commit_move(
        old_path, final_folder, base_stem, suffix, skip_rename,
        fs_path=extended_path,
    )


def _build_commit_args(asset: dict[str, Any], target_file: Path) -> list[str]:
    """Build ExifTool args for one asset.

    Thin facade wrapper: the extension sets are read at call time so
    ``reload_config()`` rebinding (and monkeypatching) stay effective.
    """
    return _engine_commit._build_commit_args(
        asset,
        target_file,
        document_extensions=DOCUMENT_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        video_extensions=VIDEO_EXTENSIONS,
    )


def _execute_commit_structured(
    asset: dict[str, Any],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
) -> dict[str, Any]:
    """Structured single commit, with the current extension sets supplied."""
    return _engine_commit._execute_commit_structured(
        asset, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=DOCUMENT_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        video_extensions=VIDEO_EXTENSIONS,
        fs_path=extended_path,
    )


def execute_commit(
    asset: dict[str, Any],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
) -> str | Path:
    """Legacy single-commit wrapper, with the current extension sets supplied."""
    return _engine_commit.execute_commit(
        asset, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=DOCUMENT_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        video_extensions=VIDEO_EXTENSIONS,
        fs_path=extended_path,
    )


def _execute_commit_batch_structured(
    assets: list[dict[str, Any]],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
) -> list[dict[str, Any]]:
    """Structured batch commit, with the current extension sets supplied."""
    return _engine_commit._execute_commit_batch_structured(
        assets, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=DOCUMENT_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        video_extensions=VIDEO_EXTENSIONS,
        fs_path=extended_path,
    )


def execute_commit_batch(
    assets: list[dict[str, Any]],
    target_dir: Path,
    sort_into_folders: bool,
    exiftool_session: Any,
    skip_rename: bool = False,
    skip_metadata: bool = False,
) -> list[str | Path]:
    """Legacy batch-commit wrapper, with the current extension sets supplied."""
    return _engine_commit.execute_commit_batch(
        assets, target_dir, sort_into_folders, exiftool_session,
        skip_rename=skip_rename, skip_metadata=skip_metadata,
        document_extensions=DOCUMENT_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        video_extensions=VIDEO_EXTENSIONS,
        fs_path=extended_path,
    )


# -----------------------------------------------------------------------------
# 5b. SESSION PERSISTENCE
# -----------------------------------------------------------------------------

SESSION_DIR = USER_DATA_DIR / "sessions"


def save_session(
    staged_assets: list[dict[str, Any]],
    uploaded_files: dict[str, Path],
    settings: dict[str, Any],
) -> Path:
    """Save session state to a JSON file for later restoration.

    Thin facade wrapper: the session directory is read at call time so
    ``reload_config()`` rebinding and monkeypatching stay effective.
    """
    return _engine_sessions.save_session(
        staged_assets,
        uploaded_files,
        settings,
        session_dir=SESSION_DIR,
    )


def list_sessions() -> list[dict[str, Any]]:
    """Return list of saved sessions sorted by date (newest first).

    Thin facade wrapper: the session directory is read at call time so
    ``reload_config()`` rebinding and monkeypatching stay effective.
    """
    return _engine_sessions.list_sessions(session_dir=SESSION_DIR)


delete_session = _engine_sessions.delete_session
_valid_session_asset = _engine_sessions._valid_session_asset
load_session = _engine_sessions.load_session


# -----------------------------------------------------------------------------
# 5c. UNDO / ROLLBACK
# -----------------------------------------------------------------------------

UNDO_DIR = USER_DATA_DIR
UNDO_LOG_FILE = UNDO_DIR / "undo_log.jsonl"


def log_commit_batch(
    batch_id: str,
    target_dir: str,
    records: list[dict[str, Any]],
) -> Path:
    """Write a commit batch to the undo log for potential rollback.

    Args:
        batch_id: Unique identifier for this commit batch (UUID).
        target_dir: Destination directory the files were committed to.
        records: List of per-asset dicts with original_path, new_path, category, tags.

    Returns:
        Path to the undo log file.

    Thin facade wrapper: the undo directory and log file are read at call
    time so ``reload_config()`` rebinding and monkeypatching stay effective.
    """
    return _engine_undo.log_commit_batch(
        batch_id,
        target_dir,
        records,
        undo_dir=UNDO_DIR,
        undo_log_file=UNDO_LOG_FILE,
    )


def list_undo_batches() -> list[dict[str, Any]]:
    """Return a list of undoable commit batches (most recent first).

    Thin facade wrapper: the undo log file is read at call time so
    ``reload_config()`` rebinding and monkeypatching stay effective.
    """
    return _engine_undo.list_undo_batches(undo_log_file=UNDO_LOG_FILE)


def _rewrite_undo_log(batches_chronological: list[dict[str, Any]]) -> None:
    """Atomically rewrite undo_log.jsonl from batches in chronological order.

    Writes to a temp file in the same directory and os.replace()s it, so a
    crash mid-rewrite cannot truncate the log (the old in-place "w" rewrite
    could lose every batch).

    Thin facade wrapper: the undo directory and log file are read at call
    time so ``reload_config()`` rebinding and monkeypatching stay effective.
    """
    return _engine_undo._rewrite_undo_log(
        batches_chronological,
        undo_dir=UNDO_DIR,
        undo_log_file=UNDO_LOG_FILE,
    )


def rollback_last_batch(batch_id: str | None = None) -> dict[str, Any]:
    """Revert a commit batch (the most recent one, or ``batch_id`` if given).

    Moves files back to original paths and strips injected metadata.
    Per-record completion is persisted after every record, so a partial
    rollback retried later resumes where it left off instead of reporting
    the same failures forever. A recreated file at the original path is
    never overwritten: the restored file lands at a suffixed name instead.
    Batches written before per-record completion existed have no
    "completed" flags and are treated as entirely pending (as before).

    Thin facade wrapper: the undo directory, log file and ExifTool factory
    are read at call time so ``reload_config()`` rebinding and
    monkeypatching stay effective.

    Returns:
        Dict with ok, restored, failed, errors, batch_id keys.
    """
    return _engine_undo.rollback_last_batch(
        batch_id,
        undo_dir=UNDO_DIR,
        undo_log_file=UNDO_LOG_FILE,
        exif_factory=ExifToolSession,
        fs_path=extended_path,
    )


# -----------------------------------------------------------------------------
# 5d. DUPLICATE DETECTION
# -----------------------------------------------------------------------------

def compute_asset_hash(file_path: str | Path) -> str | None:
    """Compute an asset hash, using the current engine configuration.

    Thin facade wrapper: ``engine_hashing`` never reads engine globals, so the
    extension sets and helpers are passed at call time. That keeps
    ``reload_config()`` rebinding (and monkeypatching) effective.
    """
    return _engine_hashing.compute_asset_hash(
        file_path,
        video_extensions=VIDEO_EXTENSIONS,
        image_extensions=IMAGE_EXTENSIONS,
        audio_extensions=AUDIO_EXTENSIONS,
        document_extensions=DOCUMENT_EXTENSIONS,
        resolve_binary_path=_resolve_binary_path,
        get_video_duration=get_video_duration,
        extract_text_from_file=extract_text_from_file,
        no_window=_NO_WINDOW,
    )


# Exact-content grouping is pure file I/O and needs no engine configuration,
# so it is re-exported directly instead of being wrapped.
exact_duplicate_groups = _engine_hashing.exact_duplicate_groups


_chromaprint_similarity = _engine_hashing._chromaprint_similarity


def find_duplicates(staged_assets: list[dict[str, Any]], threshold: int = 10) -> list[dict[str, Any]]:
    """Find duplicate pairs among staged assets using the current engine config.

    Thin facade wrapper: the asset hash function is looked up at call time so
    monkeypatching ``engine.compute_asset_hash`` keeps working.
    """
    return _engine_hashing.find_duplicates(
        staged_assets,
        threshold=threshold,
        hash_fn=compute_asset_hash,
    )


# _chromaprint_similarity is re-exported above from engine_hashing.


# -----------------------------------------------------------------------------
# 6. BOOTSTRAP & ENVIRONMENT
# -----------------------------------------------------------------------------


def _resolve_binary_path(name: str) -> str | None:
    """Resolve the filesystem path of a binary.

    Search order:
      1. ``USER_DATA_DIR/bin/<name>`` then ``<name>.exe``
      2. PyInstaller ``_MEIPASS/bin/<name>`` then ``<name>.exe``
      3. ``PATH`` (``shutil.which``)

    Args:
        name: Binary name (e.g. 'ffmpeg', 'exiftool', 'llama-server.exe').

    Returns:
        Absolute path to the binary, or None if not found.
    """
    names = [name]
    if not name.lower().endswith(".exe"):
        names.append(name + ".exe")

    search_dirs = [Path(USER_DATA_DIR) / "bin"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(Path(meipass) / "bin")

    for directory in search_dirs:
        for candidate_name in names:
            candidate = directory / candidate_name
            if candidate.is_file():
                return str(candidate)

    return shutil.which(name)


def _llamacpp_server_running() -> bool:
    """Return True if a local llama.cpp ``llama-server`` answers on its API port."""
    host, port = _llamacpp_host_port()
    scheme = "http"
    url = f"{scheme}://{host}:{port}"
    try:
        resp = requests.get(f"{url}/v1/models", timeout=2)
        return resp.status_code == 200
    except Exception:
        return False


def disk_free_bytes(path: str | Path | None = None) -> int | None:
    """Free bytes on the volume holding ``path`` (default: the data dir).

    Walks up to the nearest existing ancestor so a not-yet-created data
    dir on a fresh install still reports its volume's free space.
    """
    target = Path(path) if path else USER_DATA_DIR
    while not target.exists():
        if target.parent == target:
            return None
        target = target.parent
    try:
        return shutil.disk_usage(target).free
    except OSError:
        return None


def check_environment(profile: list[str] | None = None) -> dict[str, Any]:
    """Verify all required tools and services are available.

    Args:
        profile: Use-case keys (from SETUP_USE_CASES). When provided, only the
            dependencies that profile actually needs are treated as critical —
            e.g. a documents-only user is not blocked by a missing FFmpeg.

    Returns:
        Dict with availability flags for ffmpeg, exiftool, llama.cpp, and error list.
    """
    profile = profile or []
    needs = use_cases_needs(profile) if profile else {"ffmpeg", "exiftool"}
    ffmpeg_path = _resolve_binary_path("ffmpeg")
    exiftool_path = _resolve_binary_path("exiftool")
    model_available = False
    vision_models: list[str] = []
    text_models: list[str] = []
    errors = []

    if not ffmpeg_path and "ffmpeg" in needs:
        errors.append("FFmpeg not found. Install FFmpeg and add it to your PATH.")

    if not exiftool_path and "exiftool" in needs:
        errors.append("ExifTool not found. Install ExifTool and add it to your PATH.")

    # Primary (now only) local runtime: a llama.cpp llama-server (OpenAI-compatible).
    llamacpp_running = _llamacpp_server_running()
    if not llamacpp_running:
        errors.append("llama.cpp server is not running. Run the setup wizard or start llama-server.")
    else:
        provider = get_provider("llamacpp")
        local_models = provider.available_models()
        for name in local_models:
            if _is_vision_model(name):
                vision_models.append(name)
                model_available = True
            else:
                text_models.append(name)
        # The configured projector is the authoritative vision signal: a
        # user-supplied GGUF usually has a name the prefix list cannot know.
        llamacpp_cfg = config.get("model", {}).get("llamacpp", {})
        mmproj = str(llamacpp_cfg.get("mmproj_path") or "")
        if (mmproj and Path(mmproj).exists()) or llamacpp_cfg.get("vision") is True:
            configured_name = str(llamacpp_cfg.get("gguf_name") or "")
            if configured_name and configured_name not in vision_models:
                vision_models.append(configured_name)
            model_available = True
        # A documents-only profile can run on a text model alone.
        if not model_available and profile and local_models and "vision_model" not in needs:
            model_available = True

    # Whether the ACTIVE model reads images, which is stronger than "some
    # vision model exists". Unknown when nothing is configured (an external
    # server may still be serving a vision model).
    active_vision: bool | None = None
    if llamacpp_running:
        llamacpp_cfg = config.get("model", {}).get("llamacpp", {}) or {}
        configured = str(
            llamacpp_cfg.get("gguf_name") or llamacpp_cfg.get("gguf_path") or ""
        )
        if active_model_reads_images():
            active_vision = True
        elif configured:
            active_vision = False

    return {
        "ffmpeg": bool(ffmpeg_path),
        "exiftool": bool(exiftool_path),
        "llamacpp_running": llamacpp_running,
        "model_available": model_available,
        "active_vision": active_vision,
        "vision_models": vision_models,
        "text_models": text_models,
        "text_model_available": bool(text_models),
        "errors": errors,
    }


def _parse_version(version: str) -> tuple[int, int, int]:
    """Parse a version string like 'v1.6.0' or '1.4.1' into a comparable tuple."""
    import re
    match = re.match(r"[vV]?(\d+)\.(\d+)\.(\d+)", version.strip())
    if not match:
        return (0, 0, 0)
    return tuple(int(g) for g in match.groups())  # type: ignore[return-value]


def check_for_updates() -> dict[str, Any]:
    """Check GitHub releases for a newer version of the application.

    Returns:
        Dict with 'current', 'latest', 'update_available', 'download_url', 'ok'.
    """
    try:
        resp = requests.get(
            "https://api.github.com/repos/Abdulmusawwir/ai-media-renamer/releases/latest",
            timeout=5
        )
        data = resp.json()
        latest = data.get("tag_name", "")
        return {
            "current": VERSION,
            "latest": latest,
            "update_available": bool(latest) and _parse_version(latest) > _parse_version(VERSION),
            "download_url": data.get("html_url", ""),
            "ok": True,
        }
    except Exception as exc:
        return {"ok": False, "current": VERSION, "latest": "", "update_available": False,
                "download_url": "", "error": str(exc)}


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Return the lowercase hex SHA-256 digest of a file, streaming in chunks.

    Args:
        path: File to hash (may be large, e.g. multi-GB GGUF models).
        chunk_size: Read chunk size in bytes.

    Returns:
        Lowercase 64-char hex digest.
    """
    hasher = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_sha256(path: str | Path, expected: str, label: str) -> None:
    """Raise if a file's SHA-256 digest does not match the published value.

    Args:
        path: File to verify.
        expected: Expected lowercase 64-char hex digest (whitespace-tolerant).
        label: Human-readable name for error messages.

    Raises:
        RuntimeError: When the computed digest differs from ``expected``.
    """
    expected = expected.strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise RuntimeError(f"invalid expected SHA-256 digest for {label}: {expected}")
    actual = sha256_file(path)
    if actual != expected:
        raise RuntimeError(
            f"SHA-256 mismatch for {label}: expected {expected}, got {actual}"
        )


def download_file(url: str, dest: Path,
                  progress_callback: Callable[[int, int], None] | None = None,
                  chunk_size: int = 8192,
                  expected_sha256: str | None = None) -> bool:
    """Download a file from an HTTPS URL with optional progress callback.

    HTTPS is mandatory: plain-HTTP downloads are rejected outright. When
    ``expected_sha256`` is supplied, the downloaded bytes are verified against
    the published digest before the file is accepted; a mismatch raises
    ``RuntimeError`` and the partial file is removed. Transport failures keep
    the ``.part`` file so a later call resumes with a Range request.

    Args:
        url: HTTPS URL to download.
        dest: Destination file path.
        progress_callback: Optional function receiving (bytes_downloaded, total_bytes).
        chunk_size: Read chunk size in bytes.
        expected_sha256: Published SHA-256 hex digest to verify against.

    Returns:
        True on successful download.

    Raises:
        ValueError: When ``url`` is not HTTPS.
        RuntimeError: When the downloaded file fails SHA-256 verification.
        requests exceptions on network failure.
    """
    if not url.lower().startswith("https://"):
        raise ValueError(f"Refusing to download over insecure transport: {url}")
    tmp = dest.with_suffix(".part")
    checksum_failed = False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        existing = tmp.stat().st_size if tmp.exists() else 0
        headers = {"Range": f"bytes={existing}-"} if existing else {}
        resp = requests.get(url, stream=True, timeout=30, headers=headers)
        if resp.status_code == 416 and existing:
            # The partial file already covers the whole resource (a previous
            # attempt died after the last byte). Fall through to verification
            # by treating the .part file as complete.
            tmp.rename(dest)
            if expected_sha256:
                try:
                    verify_sha256(dest, expected_sha256, dest.name)
                except Exception:
                    checksum_failed = True
                    dest.unlink(missing_ok=True)
                    raise
            return True
        resp.raise_for_status()
        if not resp.url.lower().startswith("https://"):
            raise ValueError(f"Refusing to follow redirect to insecure transport: {resp.url}")
        if resp.status_code == 206 and existing:
            downloaded = existing
            range_total = resp.headers.get("content-range", "")
            if "/" in range_total:
                downloaded_total = range_total.rsplit("/", 1)[-1]
                if downloaded_total.isdigit():
                    total = int(downloaded_total)
                else:
                    total = existing + int(resp.headers.get("content-length", 0))
            else:
                total = existing + int(resp.headers.get("content-length", 0))
            mode = "ab"
        else:
            downloaded = 0
            total = int(resp.headers.get("content-length", 0))
            mode = "wb"
        with open(tmp, mode) as f:
            for chunk in resp.iter_content(chunk_size=chunk_size):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback and total:
                        progress_callback(downloaded, total)
        tmp.rename(dest)
        if expected_sha256:
            try:
                verify_sha256(dest, expected_sha256, dest.name)
            except Exception:
                checksum_failed = True
                dest.unlink(missing_ok=True)
                raise
        return True
    except Exception:
        # Keep the .part file on transport failures so a retry resumes with a
        # Range request instead of starting a multi-GB download over. Only a
        # checksum failure discards it (the bytes are provably wrong).
        if checksum_failed and tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


# -----------------------------------------------------------------------------
# 5d. LLAMA.CPP RUNTIME INSTALL + LIFECYCLE (wizard-driven default runtime)
# -----------------------------------------------------------------------------

# GGUF files are stored under the user data dir so they survive app re-installs.
LLAMACPP_MODELS_DIR = USER_DATA_DIR / "models"
# Older builds downloaded models into the per-user cache; migrate them once.
LEGACY_MODELS_DIR = Path.home() / ".cache" / "ai-media-renamer" / "models"
LLAMACPP_SERVER_EXE = "llama-server.exe"

LLAMACPP_GGUF_FILENAMES: dict[str, tuple[str, str]] = {
    "qwen2.5vl:7b": ("qwen2-vl-7b-q4_k_m.gguf", "mmproj-qwen2-vl-7b-q8_0.gguf"),
    "qwen2.5vl:2b": ("qwen2-vl-2b-q4_k_m.gguf", "mmproj-qwen2-vl-2b-q8_0.gguf"),
    "qwen2.5:3b": ("qwen2.5-3b-instruct-q4_k_m.gguf", ""),
}


def _llamacpp_gguf_paths(model_name: str) -> tuple[Path, Path]:
    """Return (gguf_path, mmproj_path) where a GGUF catalog model lives.

    Args:
        model_name: Catalog model name (e.g. 'qwen2.5vl:7b').

    Returns:
        (Path to the main GGUF, Path to the mmproj — empty Path when the
        model is text-only).
    """
    gguf_file, mmproj_file = LLAMACPP_GGUF_FILENAMES.get(
        model_name, (model_name.replace(":", "-") + ".gguf", "")
    )
    model_dir = _llamacpp_model_dir()
    mmproj = model_dir / mmproj_file if mmproj_file else Path("")
    return model_dir / gguf_file, mmproj


def _llamacpp_model_dir() -> Path:
    """Return the directory GGUF models are downloaded into.

    Reads ``model.llamacpp.model_dir`` from config when present, otherwise
    defaults to ``LLAMACPP_MODELS_DIR`` (``USER_DATA_DIR/models``).
    """
    configured = config.get("model", {}).get("llamacpp", {}).get("model_dir")
    if configured:
        return Path(configured).expanduser()
    return LLAMACPP_MODELS_DIR


def _migration_enabled() -> bool:
    """Return True when model migration should run (frozen or ``AMR_DATA_DIR``)."""
    return is_frozen() or _has_data_dir_override()


def _move_model_file(src: Path, dst: Path) -> Path:
    """Move ``src`` to ``dst`` atomically without overwriting ``dst``.

    Same-volume moves use :func:`os.replace`. Cross-volume moves (any
    ``OSError`` from ``os.replace``) copy to ``<dst>.part``, flush and fsync
    it, atomically replace the destination, then delete the source. On
    failure the source is left intact and the partial file is removed.
    """
    if dst.exists():
        raise FileExistsError(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dst)
        return dst
    except OSError:
        pass

    part = dst.with_name(dst.name + ".part")
    try:
        with open(src, "rb") as fsrc, open(part, "wb") as fdst:
            shutil.copyfileobj(fsrc, fdst)
            fdst.flush()
            os.fsync(fdst.fileno())
        os.replace(part, dst)
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise
    try:
        src.unlink()
    except OSError:
        logging.getLogger("video_renamer").warning(
            "model migration: copied %s but could not delete the source", src
        )
    return dst


def _is_model_file(name: str) -> bool:
    """Return True for GGUF files, mmproj files, and ``mmproj*`` names."""
    lowered = name.lower()
    return lowered.endswith((".gguf", ".mmproj")) or "mmproj" in lowered


def migrate_llamacpp_models() -> list[Path]:
    """Move legacy GGUF/mmproj files into the active model directory.

    No-op unless running frozen or with ``AMR_DATA_DIR`` set. Existing
    destinations are never overwritten. Returns the destination paths moved.
    """
    if not _migration_enabled():
        return []
    source = LEGACY_MODELS_DIR
    dest = _llamacpp_model_dir()
    if not source.is_dir():
        return []
    try:
        if source.resolve() == dest.resolve():
            return []
    except OSError:
        if source == dest:
            return []

    log = logging.getLogger("video_renamer")
    moved: list[Path] = []
    for src in sorted(source.iterdir()):
        if not src.is_file() or not _is_model_file(src.name):
            continue
        dst = dest / src.name
        if dst.exists():
            log.info("model migration: skipped %s (destination exists)", dst)
            continue
        try:
            moved.append(_move_model_file(src, dst))
        except OSError as exc:
            log.warning("model migration: failed to move %s: %s", src, exc)
            continue
        log.info("model migration: moved %s -> %s", src, dst)
    return moved


def migrate_llamacpp_paths() -> bool:
    """Point config at a catalog GGUF found in ``LLAMACPP_MODELS_DIR``.

    Only repairs an onboarded install whose ``gguf_path`` is empty. Returns
    True when config was updated and saved.
    """
    if not _migration_enabled():
        return False
    if not load_setup_profile().get("onboarded"):
        return False
    llamacpp = config.get("model", {}).get("llamacpp", {})
    if llamacpp.get("gguf_path"):
        return False
    model_dir = _llamacpp_model_dir()
    for gguf_name, mmproj_name in LLAMACPP_GGUF_FILENAMES.values():
        gguf = model_dir / gguf_name
        if not gguf.exists():
            continue
        mmproj = model_dir / mmproj_name if mmproj_name else None
        target = config.setdefault("model", {}).setdefault("llamacpp", {})
        target["gguf_path"] = str(gguf)
        target["mmproj_path"] = str(mmproj) if mmproj and mmproj.exists() else ""
        save_config()
        return True
    return False


_MODEL_MIGRATION_LOCK = threading.Lock()
_MODEL_MIGRATION_THREAD: threading.Thread | None = None
_MODEL_MIGRATION_RUNNING = False
_MODEL_MIGRATION_STARTED = False


def is_model_migration_running() -> bool:
    """Return True while the background model migration thread is active."""
    return _MODEL_MIGRATION_RUNNING


def wait_for_model_migration(timeout: float = 300) -> bool:
    """Wait for the background migration to finish.

    Returns False when it is still running after ``timeout`` seconds.
    """
    deadline = time.monotonic() + max(0.0, timeout)
    while is_model_migration_running():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _run_model_migration() -> None:
    """Run both migration passes, always clearing the running flag."""
    global _MODEL_MIGRATION_RUNNING
    try:
        migrate_llamacpp_models()
        migrate_llamacpp_paths()
    except Exception:
        logging.getLogger("video_renamer").exception("model migration failed")
    finally:
        _MODEL_MIGRATION_RUNNING = False


def start_model_migration() -> None:
    """Start the one-time legacy model migration in a daemon thread."""
    global _MODEL_MIGRATION_RUNNING, _MODEL_MIGRATION_THREAD, _MODEL_MIGRATION_STARTED
    if not _migration_enabled():
        return
    with _MODEL_MIGRATION_LOCK:
        if _MODEL_MIGRATION_STARTED:
            return
        _MODEL_MIGRATION_STARTED = True
        _MODEL_MIGRATION_RUNNING = True
        thread = threading.Thread(
            target=_run_model_migration,
            name="amr-model-migration",
            daemon=True,
        )
        _MODEL_MIGRATION_THREAD = thread
        thread.start()


def _maybe_mirror_url(url: str) -> str:
    """Rewrite a HuggingFace URL to a mirror if ``AMR_HF_MIRROR`` is set.

    Used so air-gapped / slow-HF regions can fetch GGUF files from a mirror
    (e.g. ``hf-mirror.com``) without changing the catalog.
    """
    mirror = os.environ.get("AMR_HF_MIRROR", "").strip()
    if mirror:
        return url.replace("https://huggingface.co", mirror.rstrip("/"))
    return url


def download_llamacpp_model(name: str,
                            on_progress: Callable[[int, int], None] | None = None) -> str:
    """Download a GGUF model from the ``LLAMACPP_GGUF_CATALOG`` to the model dir.

    The model directory is resolved via :func:`_llamacpp_model_dir` (config
    ``model.llamacpp.model_dir`` or ``~/.cache/ai-media-renamer/models``). The
    download streams in chunks and invokes ``on_progress(downloaded, total)``
    when provided. The downloaded bytes are verified against the catalog's
    published SHA-256.

    Args:
        name: Catalog model name (e.g. ``'qwen2.5vl:7b'``).
        on_progress: Optional callback receiving (bytes_downloaded, total_bytes).

    Returns:
        Absolute path (str) to the downloaded main GGUF file.

    Raises:
        ValueError: If ``name`` is not present in the catalog.
    """
    if not wait_for_model_migration():
        raise RuntimeError("models are still being migrated")
    entry = next((m for m in LLAMACPP_GGUF_CATALOG if m["name"] == name), None)
    if entry is None:
        available = ", ".join(m["name"] for m in LLAMACPP_GGUF_CATALOG)
        raise ValueError(f"Unknown model '{name}'. Available: {available}")

    model_dir = _llamacpp_model_dir()
    model_dir.mkdir(parents=True, exist_ok=True)

    gguf_file = LLAMACPP_GGUF_FILENAMES.get(name, (name.replace(":", "-") + ".gguf", ""))[0]
    dest = model_dir / gguf_file

    url = _maybe_mirror_url(entry["url"])
    download_file(
        url,
        dest,
        progress_callback=on_progress,
        expected_sha256=entry.get("sha256"),
    )
    return str(dest)


def configure_llamacpp_install(model_name: str, gguf_path: Path,
                               mmproj_path: Path | None = None,
                               make_default: bool = True) -> None:
    """Record a wizard-installed llama.cpp runtime in config and persist it.

    Args:
        model_name: Model name the server advertises (e.g. 'qwen2.5vl:7b').
        gguf_path: Path to the loaded GGUF model file.
        mmproj_path: Optional vision-projector file (mmproj).
        make_default: Also make the app start on the llama.cpp runtime with
            this as its active model.
    """
    previous = dict(config["model"].get("llamacpp") or {})
    config["model"]["llamacpp"] = {
        "base_url": LLAMACPP_DEFAULT_URL,
        "gguf_name": model_name,
        "gguf_path": str(gguf_path),
        "mmproj_path": str(mmproj_path) if mmproj_path else "",
        "vision": bool(mmproj_path),
    }
    # A custom llama-server path is machine-wide, so a catalog install keeps it;
    # context/extra-args tuning belonged to the previous model and is dropped.
    if previous.get("server_exe"):
        config["model"]["llamacpp"]["server_exe"] = previous["server_exe"]
    providers = config["model"].setdefault("providers", {})
    providers.setdefault("llamacpp", {})
    providers["llamacpp"]["models"] = [model_name]
    providers["llamacpp"]["selected_model"] = model_name
    if make_default:
        config["model"]["name"] = model_name
        config["model"]["text_model"] = model_name
        config["model"]["last_provider"] = "llamacpp"
    save_config()


def _is_loopback_url(url: str) -> bool:
    """Return True when ``url`` points at this machine (127.0.0.0/8, ::1, localhost)."""
    import urllib.parse

    try:
        host = (urllib.parse.urlsplit(str(url)).hostname or "").strip().lower()
    except ValueError:
        return False
    if host in {"localhost", "::1", "0:0:0:0:0:0:0:1"}:
        return True
    return host.startswith("127.")


def _llamacpp_host_port() -> tuple[str, int]:
    """Return (host, port) parsed from the llama.cpp base URL.

    Defaults to ``127.0.0.1`` / ``8080`` when the URL carries no explicit
    host or port.
    """
    import urllib.parse
    base = _llamacpp_base_url()
    host_port = base.split("/v1")[0]
    parsed = urllib.parse.urlsplit(host_port)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8080
    if host in {"0.0.0.0", "::", "[::]"}:
        # A launcher may bind every interface; this app always talks to the
        # loopback address and never re-exposes the model on the network.
        logging.getLogger("video_renamer").warning(
            "llama.cpp base URL binds %s; using 127.0.0.1 for the local server", host
        )
        host = "127.0.0.1"
    return host, port


def _llamacpp_server_args(exe: str, llamacpp: dict[str, Any]) -> list[str]:
    """Build the ``llama-server`` command line for the configured model.

    Honours the optional ``ctx`` (context size), ``extra_args`` (free-form
    flags such as ``-ngl 99 --flash-attn on``) and ``mmproj_path`` config keys,
    so a user-supplied model can be tuned without editing code.

    Args:
        exe: Resolved path to ``llama-server``.
        llamacpp: The ``model.llamacpp`` config section.

    Returns:
        Argument vector ready for ``subprocess.Popen``.
    """
    host, port = _llamacpp_host_port()
    ctx = llamacpp.get("ctx") or MODEL_NUM_CTX
    args = [exe, "-m", str(llamacpp.get("gguf_path", "")),
            "--host", host, "--port", str(port), "-c", str(ctx)]
    alias = llamacpp.get("gguf_name", "")
    if alias:
        args += ["--alias", alias]
    mmproj = llamacpp.get("mmproj_path", "")
    if mmproj and Path(mmproj).exists():
        args += ["--mmproj", mmproj]
    extra = str(llamacpp.get("extra_args") or "").strip()
    if extra:
        import shlex
        try:
            # posix=False keeps Windows backslashes intact; strip the quotes it
            # leaves on quoted tokens (e.g. a path with spaces).
            args += [token.strip('"') for token in shlex.split(extra, posix=False)]
        except ValueError:
            logging.getLogger("video_renamer").warning(
                "ignoring malformed model.llamacpp.extra_args: %r", extra
            )
    return args


_LLAMACPP_LOCK = threading.Lock()
_llamacpp_proc: subprocess.Popen | None = None
_llamacpp_proc_healthy = False
_llamacpp_proc_pending = False


def _wait_for_llamacpp_server(timeout: int) -> bool:
    """Poll the llama.cpp API until it answers or ``timeout`` seconds pass."""
    deadline = time.time() + max(0, timeout)
    while time.time() < deadline:
        if _llamacpp_server_running():
            return True
        time.sleep(1)
    return False


def _stop_owned_process_locked() -> bool:
    """Terminate the owned server. Caller must hold ``_LLAMACPP_LOCK``.

    Ownership is cleared only after the process is gone. If termination raises
    (a Windows handle race or access error), the handle is restored so a later
    :func:`stop_llamacpp_server` can retry instead of leaking the process.

    Returns:
        True when an owned process was stopped, False otherwise.
    """
    global _llamacpp_proc, _llamacpp_proc_healthy, _llamacpp_proc_pending
    proc = _llamacpp_proc
    if proc is None:
        return False
    if proc.poll() is not None:
        _llamacpp_proc = None
        _llamacpp_proc_healthy = False
        _llamacpp_proc_pending = False
        return False
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
            proc.wait(timeout=5)
    except Exception:
        _llamacpp_proc = proc
        return False
    _llamacpp_proc = None
    _llamacpp_proc_healthy = False
    _llamacpp_proc_pending = False
    return True


def ensure_llamacpp_server(timeout: int = 40) -> bool:
    """Start the configured llama.cpp server if it is not already running.

    Uses the model paths recorded by ``configure_llamacpp_install``. Returns
    True when a server answers on the API port (either already running or
    freshly started). A single lock guards the spawn so startup and the first
    analysis cannot launch two servers; the spawned ``Popen`` is retained in
    ``_llamacpp_proc`` so :func:`stop_llamacpp_server` only stops a process this
    app started.

    A spawn whose startup wait fails is stopped and forgotten, so a live but
    unresponsive owned server cannot suppress respawn on later calls.

    Args:
        timeout: Maximum seconds to wait for the server to come up.
    """
    global _llamacpp_proc, _llamacpp_proc_healthy, _llamacpp_proc_pending
    spawned_proc = None
    with _LLAMACPP_LOCK:
        # Drop handles left behind by servers that already exited (crash or
        # manual stop) so a fresh spawn is allowed instead of being blocked.
        if _llamacpp_proc is not None and _llamacpp_proc.poll() is not None:
            _llamacpp_proc = None
            _llamacpp_proc_healthy = False
            _llamacpp_proc_pending = False
        if not wait_for_model_migration():
            logging.getLogger("video_renamer").warning("models are still being migrated")
            return False
        if _llamacpp_server_running():
            if _llamacpp_proc is not None:
                _llamacpp_proc_healthy = True
                _llamacpp_proc_pending = False
            return True
        # A live process that never answered (bad model, hung load, failed
        # bind) must not block respawn: replace it. Skip while another caller is
        # still waiting on this same spawn.
        if (_llamacpp_proc is not None
                and not _llamacpp_proc_pending
                and not _llamacpp_proc_healthy):
            _stop_owned_process_locked()
            if _llamacpp_proc is not None:
                return False
        if _llamacpp_proc is None:
            llamacpp = config.get("model", {}).get("llamacpp", {})
            exe = ""
            configured_exe = str(llamacpp.get("server_exe") or "").strip()
            if configured_exe and Path(configured_exe).is_file():
                exe = configured_exe
            if not exe:
                exe = _resolve_binary_path(LLAMACPP_SERVER_EXE) or ""
            if not exe:
                bundled = USER_DATA_DIR / "bin" / LLAMACPP_SERVER_EXE
                if bundled.exists():
                    exe = str(bundled)
            if not exe:
                return False
            gguf = llamacpp.get("gguf_path", "")
            if not gguf or not Path(gguf).exists():
                return False
            args = _llamacpp_server_args(exe, llamacpp)
            log_dir = Path(LOG_DIR)
            try:
                log_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            server_log = log_dir / "llamacpp_server.log"
            try:
                log_fh = open(server_log, "w", encoding="utf-8", errors="replace")
            except OSError:
                log_fh = None
            # CREATE_NO_WINDOW alone (never DETACHED_PROCESS): for a console
            # subsystem binary spawned from a windowed/console-less parent,
            # CREATE_NO_WINDOW is ignored when combined with DETACHED_PROCESS,
            # so Windows may refuse to open the exe ("Error when opening the
            # exe"). Redirect stdin too — a console child with no console and an
            # inherited invalid stdin handle fails with [Error 6] handle
            # invalid. stderr goes to a log file so a real server crash is
            # diagnosable instead of a silent dead-end.
            try:
                spawned_proc = subprocess.Popen(
                    args,
                    creationflags=_NO_WINDOW,
                    stdin=subprocess.DEVNULL,
                    stdout=log_fh if log_fh else subprocess.DEVNULL,
                    stderr=log_fh if log_fh else subprocess.DEVNULL,
                )
            except Exception:
                return False
            finally:
                # Close only after the spawn attempt; the child holds its own
                # duplicated handles.
                if log_fh is not None:
                    log_fh.close()
            _llamacpp_proc = spawned_proc
            _llamacpp_proc_healthy = False
            _llamacpp_proc_pending = True
    healthy = _wait_for_llamacpp_server(timeout)
    if spawned_proc is not None:
        with _LLAMACPP_LOCK:
            if _llamacpp_proc is spawned_proc:
                if healthy:
                    _llamacpp_proc_healthy = True
                    _llamacpp_proc_pending = False
                else:
                    # Failed startup: stop the owned server so the next call can
                    # spawn a fresh one instead of burning the timeout again.
                    _stop_owned_process_locked()
    return healthy


def stop_llamacpp_server() -> bool:
    """Stop the llama-server process this app started, if any.

    Only the process retained in ``_llamacpp_proc`` is touched; a server that
    was already running (or one started outside the app) is never terminated.

    Returns:
        True when an owned process was stopped, False when there was nothing
        to stop (or the stop failed and ownership was retained for a retry).
    """
    with _LLAMACPP_LOCK:
        return _stop_owned_process_locked()


def _normalise_path_text(text: str) -> str:
    """Return ``text`` in NFC on macOS, unchanged everywhere else.

    macOS stores filenames decomposed (NFD) while user input is usually
    precomposed (NFC), so two spellings of the same name must compare equal
    there. Windows and Linux preserve whatever bytes they were given, so their
    behaviour must not change.
    """
    if _is_macos():
        return unicodedata.normalize("NFC", text)
    return text


def _path_key(path: str | Path) -> str:
    """Return a case-insensitive identity for a path (Windows-aware)."""
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = str(path)
    return _normalise_path_text(resolved).lower()


def _pair_mmproj(model_path: Path, projectors: list[Path],
                 allow_fallback: bool = False) -> Path | None:
    """Best-effort match of a GGUF to a vision projector in the same folder.

    Scores each ``mmproj*`` file by how many of its name tokens appear in the
    model filename, so ``mmproj-Qwen2-VL-7B-Q8_0.gguf`` pairs with
    ``Qwen2-VL-7B-Instruct-Q4_K_M.gguf``. With a single model in the folder
    (``allow_fallback``), a lone projector is paired even when no token matches.
    """
    if not projectors:
        return None
    model_tokens = {
        t for t in model_path.stem.lower().replace("_", "-").replace(".", "-").split("-")
        if len(t) >= 2
    }
    best: Path | None = None
    best_score = -1
    for cand in projectors:
        cleaned = cand.stem.lower().replace("mmproj", "").replace("_", "-").replace(".", "-")
        tokens = {t for t in cleaned.split("-") if len(t) >= 2}
        score = len(tokens & model_tokens)
        if score > best_score:
            best, best_score = cand, score
    # Two shared tokens (family + size, or family + "vl") is the minimum for a
    # confident pair: a lone "qwen2" token would pair every Qwen model.
    if best_score >= 2:
        return best
    return best if allow_fallback and len(projectors) == 1 else None


def discover_llamacpp_models(extra_dirs: list[str | Path] | None = None) -> list[dict[str, Any]]:
    """Scan model folders for usable GGUF files and their vision projectors.

    Args:
        extra_dirs: Additional folders to scan (e.g. a user's own
            ``C:\\llama-cpp\\models``).

    Returns:
        One dict per GGUF: ``name``, ``path``, ``size_bytes``, ``vision``,
        ``mmproj`` (path or None) and ``active`` (matches the configured
        ``gguf_path``).
    """
    directories: list[Path] = []
    seen: set[str] = set()
    for raw in [_llamacpp_model_dir(), *(extra_dirs or [])]:
        folder = Path(raw).expanduser()
        key = _path_key(folder)
        if key in seen:
            continue
        seen.add(key)
        directories.append(folder)

    configured = str(config.get("model", {}).get("llamacpp", {}).get("gguf_path") or "")
    active_key = _path_key(configured) if configured else ""

    found: list[dict[str, Any]] = []
    for folder in directories:
        if not folder.is_dir():
            continue
        try:
            entries = sorted(folder.iterdir(), key=lambda e: e.name.lower())
        except OSError:
            continue
        ggufs = [
            e for e in entries
            if e.is_file() and e.suffix.lower() == ".gguf" and "mmproj" not in e.name.lower()
        ]
        projectors = [
            e for e in entries
            if e.is_file() and e.suffix.lower() == ".gguf" and "mmproj" in e.name.lower()
        ]
        for gguf in ggufs:
            mmproj = _pair_mmproj(gguf, projectors, allow_fallback=len(ggufs) == 1)
            try:
                size = gguf.stat().st_size
            except OSError:
                size = 0
            found.append({
                "name": gguf.stem,
                "path": str(gguf),
                "size_bytes": size,
                "vision": mmproj is not None,
                "mmproj": str(mmproj) if mmproj else None,
                "active": bool(active_key) and _path_key(gguf) == active_key,
                "fit": estimate_model_fit(gguf, mmproj),
                "metadata": _model_metadata(gguf),
            })
    found.sort(key=lambda entry: (not entry["active"], entry["name"].lower()))
    return found


# ---------------------------------------------------------------------------
# Launcher scripts (.bat / .cmd / .ps1 / .sh) as ready-made model profiles
# ---------------------------------------------------------------------------

LAUNCHER_SUFFIXES: tuple[str, ...] = (".bat", ".cmd", ".ps1", ".sh")

# Flags the app owns: it always passes its own model, projector, host and port,
# so a launcher's copy is dropped rather than duplicated on the command line.
_LAUNCHER_MODEL_FLAGS = {"-m", "--model", "--model-path"}
_LAUNCHER_MMPROJ_FLAGS = {"--mmproj", "-mm"}
_LAUNCHER_ALIAS_FLAGS = {"--alias", "-a"}
_LAUNCHER_CTX_FLAGS = {"-c", "--ctx-size"}
_LAUNCHER_HOST_FLAGS = {"--host"}
_LAUNCHER_PORT_FLAGS = {"--port"}
_LAUNCHER_OWNED_FLAGS = (
    _LAUNCHER_MODEL_FLAGS | _LAUNCHER_MMPROJ_FLAGS | _LAUNCHER_ALIAS_FLAGS
    | _LAUNCHER_CTX_FLAGS | _LAUNCHER_HOST_FLAGS | _LAUNCHER_PORT_FLAGS
)

_SET_LINE_RE = re.compile(r"^\s*set\s+([A-Za-z_]\w*)\s*=\s*(.*)$", re.IGNORECASE)
_POSIX_SET_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_]\w*)=(.*)$")
# A PowerShell assignment, optionally typed (``[string]$Dir = ...``) as the
# entries of a ``param(...)`` block are.
_PS_SET_LINE_RE = re.compile(
    r"^\s*(?:\[[^\]]*\]\s*)*\$(?:env:)?([A-Za-z_]\w*)\s*=\s*(.*)$", re.IGNORECASE
)
_PARAM_LINE_RE = re.compile(r"^\s*param\s*\((.*)\)\s*$", re.IGNORECASE)
_PERCENT_VAR_RE = re.compile(r"%([A-Za-z_]\w*)%")
_DOLLAR_VAR_RE = re.compile(r"\$(?:env:)?\{?([A-Za-z_]\w*)\}?", re.IGNORECASE)
# ``${VAR:-default}`` (and the ``${VAR-default}`` shorthand).
_DOLLAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_]\w*)(?::-|-)([^}]*)\}")
# Tokens that may precede the executable: PowerShell's ``&`` call operator,
# cmd's ``start``/``call``, and the usual shell wrappers.
_LAUNCHER_CALL_PREFIXES = {"start", "call", "&", "exec", "nohup", "sudo"}


def _launcher_basename(token: str) -> str:
    """Return the lowercase file name of a token, tolerating either slash style."""
    return token.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _split_command(text: str) -> list[str]:
    """Split a command line into tokens, honouring single and double quotes."""
    tokens: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
            else:
                current.append(ch)
        elif ch in {'"', "'"}:
            quote = ch
        elif ch.isspace():
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(ch)
    if current:
        tokens.append("".join(current))
    return tokens


def _strip_launcher_comment(line: str, *, hash_comment: bool, cmd_comment: bool) -> str:
    """Drop a trailing comment, keeping ``#``/``::`` inside quoted paths.

    Args:
        line: One physical line.
        hash_comment: ``#`` starts a comment (PowerShell, bash).
        cmd_comment: ``::`` / ``rem `` start a comment (cmd).
    """
    quote: str | None = None
    for index, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in {'"', "'"}:
            quote = ch
            continue
        at_word_start = index == 0 or line[index - 1].isspace() or line[index - 1] == "&"
        if hash_comment and ch == "#" and at_word_start:
            return line[:index]
        if cmd_comment and at_word_start:
            if line[index:index + 2] == "::":
                return line[:index]
            if line[index:index + 4].lower() == "rem ":
                return line[:index]
    return line


def _launcher_logical_lines(text: str, backslash: bool = False, *,
                            hash_comment: bool = False,
                            cmd_comment: bool = False) -> list[str]:
    """Join ``^`` (cmd), backtick (PowerShell) and ``\\`` (bash) continuations.

    Comments are removed per physical line *before* the continuation is
    detected, so a marker followed by ``# note`` still continues the command.

    Args:
        text: Script contents.
        backslash: Join lines ending in ``\\`` too. Only safe for POSIX
            scripts: a Windows path can legitimately end with a backslash.
        hash_comment: Strip ``#`` comments (PowerShell, bash).
        cmd_comment: Strip ``::`` / ``rem`` comments (cmd).
    """
    lines: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        line = _strip_launcher_comment(
            raw, hash_comment=hash_comment, cmd_comment=cmd_comment,
        ).rstrip()
        if buffer and not line.strip() and raw.strip():
            # A comment-only line inside a continuation chain neither ends the
            # command nor becomes part of it.
            continue
        marker = ""
        if line.endswith("^") or line.endswith("`"):
            marker = line[-1]
        elif backslash and line.endswith("\\"):
            marker = "\\"
        if marker:
            buffer += line[:-1] + " "
            continue
        buffer += line
        lines.append(buffer)
        buffer = ""
    if buffer.strip():
        lines.append(buffer)
    return lines


def _split_inline_flags(tokens: list[str]) -> list[str]:
    """Split ``--model=path`` into a flag and its value for the flags we read.

    Flags belonging to the server (``--temp=0.6``) are left untouched: they are
    passed through to ``llama-server`` verbatim.
    """
    out: list[str] = []
    for token in tokens:
        head, sep, tail = token.partition("=")
        if sep and head.lower() in _LAUNCHER_OWNED_FLAGS:
            out += [head, tail]
        else:
            out.append(token)
    return out


def _expand_launcher_vars(token: str, variables: dict[str, str]) -> str:
    """Substitute ``%VAR%``, ``$VAR`` and ``${VAR:-default}`` references."""
    def percent(match: re.Match[str]) -> str:
        return variables.get(match.group(1).lower(), match.group(0))

    def default(match: re.Match[str]) -> str:
        return variables.get(match.group(1).lower()) or match.group(2)

    def dollar(match: re.Match[str]) -> str:
        return variables.get(match.group(1).lower(), match.group(0))

    token = _DOLLAR_DEFAULT_RE.sub(default, token)
    return _DOLLAR_VAR_RE.sub(dollar, _PERCENT_VAR_RE.sub(percent, token))


def _collapse_join_path(tokens: list[str]) -> list[str]:
    """Fold PowerShell ``Join-Path <parent> <child>`` into one path token."""
    out: list[str] = []
    index = 0
    while index < len(tokens):
        if tokens[index].lower().lstrip("(") != "join-path":
            out.append(tokens[index])
            index += 1
            continue
        index += 1
        parts: list[str] = []
        while index < len(tokens):
            nxt = tokens[index]
            if nxt.lower() in {"-path", "-childpath"}:
                index += 1
                continue
            if nxt.startswith("-"):
                if parts:
                    break
                index += 1
                continue
            parts.append(nxt.rstrip(")"))
            index += 1
            if len(parts) == 2:
                break
        if len(parts) == 2:
            out.append(os.path.join(*parts))
        else:
            out.extend(parts)
    return out


def _resolve_launcher_value(value: str, variables: dict[str, str]) -> str:
    """Expand one assignment value, evaluating ``Join-Path`` expressions."""
    value = value.strip().rstrip(",").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1]
    expanded = _expand_launcher_vars(value, variables)
    tokens = _split_command(expanded)
    if tokens and tokens[0].lower().lstrip("(") == "join-path":
        collapsed = _collapse_join_path(tokens)
        if len(collapsed) == 1:
            return collapsed[0]
    return expanded


def _read_launcher_text(path: Path) -> str | None:
    """Read a launcher script, honouring the encoding its author's editor used.

    PowerShell 5.1 writes UTF-16LE with a BOM, other editors add a UTF-8 BOM,
    and some tools save UTF-16 without one. Reading everything as UTF-8 would
    mangle those files so badly that no command is found.

    Args:
        path: Script file.

    Returns:
        Decoded text, or ``None`` when the file cannot be read.
    """
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", errors="replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", errors="replace")
    if b"\x00" in data[:200]:
        # BOM-less UTF-16: ASCII text has a NUL in every other byte. The side
        # with fewer NULs is the text side, which tells LE from BE.
        sample = data[:400]
        if len(data) % 2:
            data = data[:-1]
        little = sample[1::2].count(0) >= sample[0::2].count(0)
        return data.decode("utf-16-le" if little else "utf-16-be", errors="replace")
    # No BOM, no NULs: cmd files are often cp1252, POSIX scripts UTF-8. Decode
    # strictly first so a non-ASCII path is never silently mangled, and only
    # fall back to replacement as a last resort.
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _resolve_launcher_path(raw: str, base: Path) -> Path:
    """Resolve a launcher path token: variables already expanded, relative to the script."""
    cleaned = raw.strip().strip('"').replace("\\", os.sep)
    candidate = Path(cleaned).expanduser()
    return candidate if candidate.is_absolute() else (base / candidate).resolve()


def _launcher_profile(tokens: list[str], base: Path, script: Path) -> dict[str, Any] | None:
    """Turn one ``llama-server`` command line into a model profile."""
    tokens = _split_inline_flags(tokens)
    model_raw = mmproj_raw = alias_raw = ctx_raw = host_raw = ""
    extra: list[str] = []
    index = 1  # token 0 is the executable
    while index < len(tokens):
        token = tokens[index]
        flag = token.lower()
        value = tokens[index + 1] if index + 1 < len(tokens) else ""
        if flag in _LAUNCHER_MODEL_FLAGS:
            model_raw = value
            index += 2
            continue
        if flag in _LAUNCHER_MMPROJ_FLAGS:
            mmproj_raw = value
            index += 2
            continue
        if flag in _LAUNCHER_ALIAS_FLAGS:
            alias_raw = value
            index += 2
            continue
        if flag in _LAUNCHER_CTX_FLAGS:
            ctx_raw = value
            index += 2
            continue
        if flag in _LAUNCHER_HOST_FLAGS:
            host_raw = value
            index += 2
            continue
        if flag in _LAUNCHER_PORT_FLAGS:
            index += 2
            continue
        extra.append(token)
        index += 1
    if not model_raw:
        return None

    model_path = _resolve_launcher_path(model_raw, base)
    mmproj_path = _resolve_launcher_path(mmproj_raw, base) if mmproj_raw else None
    warnings: list[str] = []
    if host_raw and host_raw.strip() not in {"127.0.0.1", "localhost"}:
        warnings.append(
            f"The launcher listens on {host_raw.strip()}; this app always binds "
            "127.0.0.1 so the model is not exposed on your network."
        )
    if not model_path.is_file():
        warnings.append(f"Model file not found: {model_path}")
    if mmproj_path is not None and not mmproj_path.is_file():
        warnings.append(f"Projector not found: {mmproj_path}")
        mmproj_path = None

    aliases = [part.strip() for part in alias_raw.split(",") if part.strip()]
    specific = [a for a in aliases if a.lower() not in {"local-model", "model"}]
    name = (specific or aliases or [model_path.stem])[0]
    ctx: int | None = None
    if ctx_raw:
        try:
            ctx = int(float(ctx_raw))
        except ValueError:
            ctx = None
    exe_token = tokens[0]
    exe_path = _resolve_launcher_path(exe_token, base)
    profile_id = hashlib.sha1(
        f"{script}|{model_path}|{mmproj_path}|{ctx}".encode()
    ).hexdigest()[:12]
    return {
        "id": profile_id,
        "name": name,
        "alias": name,
        "source": str(script),
        "source_name": script.name,
        "model_path": str(model_path),
        "mmproj_path": str(mmproj_path) if mmproj_path else None,
        "ctx": ctx,
        "extra_args": " ".join(extra),
        "server_exe": str(exe_path) if exe_path.is_file() else "",
        "vision": mmproj_path is not None,
        "available": model_path.is_file(),
        "warnings": warnings,
    }


def _split_param_items(body: str) -> list[str]:
    """Split a one-line ``param(...)`` body on top-level commas."""
    items: list[str] = []
    current: list[str] = []
    depth = 0
    quote: str | None = None
    for ch in body:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in {'"', "'"}:
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append("".join(current))
            current = []
            continue
        current.append(ch)
    items.append("".join(current))
    return items


def _launcher_assignments(line: str) -> list[tuple[str, str]]:
    """Variable assignments on one line (cmd, POSIX, PowerShell, param blocks)."""
    match = (
        _SET_LINE_RE.match(line)
        or _PS_SET_LINE_RE.match(line)
        or _POSIX_SET_LINE_RE.match(line)
    )
    if match:
        return [(match.group(1), match.group(2))]
    param = _PARAM_LINE_RE.match(line)
    if not param:
        return []
    assignments: list[tuple[str, str]] = []
    for part in _split_param_items(param.group(1)):
        item = _PS_SET_LINE_RE.match(part.strip())
        if item:
            assignments.append((item.group(1), item.group(2)))
    return assignments


def parse_llamacpp_launcher(path: str | Path) -> list[dict[str, Any]]:
    """Extract every ``llama-server`` invocation from a launcher script.

    Understands cmd ``^`` continuations, PowerShell backtick continuations,
    ``set VAR=value`` / ``$env:VAR`` / ``${VAR:-default}`` indirection, quoted
    paths, ``param(...)`` defaults, ``$PSScriptRoot`` with ``Join-Path``, and
    UTF-8/UTF-16 encodings with or without a BOM, so the flags a user already
    tuned by hand (``-ngl``, ``--cpu-moe``, quantized KV cache) carry over
    instead of being retyped.

    Args:
        path: Script file to read.

    Returns:
        One profile per invocation; empty when the script has no usable model.
    """
    script = Path(path).expanduser()
    text = _read_launcher_text(script)
    if text is None:
        return []
    suffix = script.suffix.lower()
    base = script.parent
    variables: dict[str, str] = {
        "~dp0": str(base) + os.sep,
        "pwd": str(base),
        "psscriptroot": str(base),
        "scriptroot": str(base),
    }
    profiles: list[dict[str, Any]] = []
    for line in _launcher_logical_lines(
        text,
        backslash=suffix == ".sh",
        hash_comment=suffix in {".ps1", ".sh"},
        cmd_comment=suffix in {".bat", ".cmd"},
    ):
        stripped = line.strip()
        if not stripped or stripped.startswith(("::", "rem ", "#")):
            continue
        assignments = _launcher_assignments(stripped)
        if assignments:
            for name, value in assignments:
                variables[name.lower()] = _resolve_launcher_value(value, variables)
            continue
        tokens = _collapse_join_path([
            _expand_launcher_vars(token, variables)
            for token in _split_command(stripped)
        ])
        start = next(
            (i for i, t in enumerate(tokens) if _launcher_basename(t) in {"llama-server", "llama-server.exe"}),
            None,
        )
        # ``taskkill /F /IM llama-server.exe`` mentions the binary but starts nothing.
        if start is None or (
            start > 0 and tokens[start - 1].lower() not in _LAUNCHER_CALL_PREFIXES
        ):
            continue
        profile = _launcher_profile(tokens[start:], base, script)
        if profile:
            profiles.append(profile)
    return profiles


def _is_windows() -> bool:
    """Return whether the app runs on Windows (tests monkeypatch this)."""
    return os.name == "nt"


def _is_macos() -> bool:
    """Return whether the app runs on macOS (tests monkeypatch this)."""
    return sys.platform == "darwin"


# Windows caps most paths at 260 characters unless LongPathsEnabled is set.
# Prefixing with the extended-length marker opts a single call out of the cap;
# 240 leaves room for the suffixes the OS appends (e.g. ``.mp4`` or ``_1``).
_LONG_PATH_THRESHOLD = 240


def extended_path(path: str | Path) -> str:
    """Return ``path`` ready for a filesystem call that may exceed MAX_PATH.

    On Windows a long, absolute path is prefixed with ``\\\\?\\`` (UNC paths
    become ``\\\\?\\UNC\\server\\share\\...``); short paths, already-prefixed
    paths and every non-Windows platform are returned unchanged. Use this only
    for the file operation itself - never for display, logging, metadata or
    comparisons, which must keep the ordinary path.
    """
    raw = str(path)
    if not _is_windows() or raw.startswith("\\\\?\\"):
        return raw
    try:
        absolute = os.path.abspath(raw)
    except (OSError, ValueError):
        return raw
    if len(absolute) < _LONG_PATH_THRESHOLD:
        return raw
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute


def _llamacpp_install_dirs() -> list[Path]:
    """Folders worth scanning for GGUFs, launchers and a llama.cpp binary.

    Ordered by confidence: the configured model folder, the app's own folder,
    the configured/detected binary's folder, then conventional installs. Drive
    roots are probed with a single ``exists`` call each, so the scan stays cheap.
    Drive letters and Windows-only environment variables are only probed on
    Windows; POSIX platforms get the conventional Unix install locations.
    """
    llamacpp = config.get("model", {}).get("llamacpp", {})
    dirs: list[Path] = []
    configured_dir = str(llamacpp.get("model_dir") or "").strip()
    if configured_dir:
        dirs.append(Path(configured_dir).expanduser())
    dirs.append(LLAMACPP_MODELS_DIR)
    configured_exe = str(llamacpp.get("server_exe") or "").strip()
    if configured_exe:
        parent = Path(configured_exe).expanduser().parent
        dirs += [parent, parent / "models"]
    resolved = _resolve_binary_path(LLAMACPP_SERVER_EXE)
    if resolved:
        parent = Path(resolved).parent
        dirs += [parent, parent / "models"]
    home = Path.home()
    dirs += [
        home / "llama.cpp", home / "llama.cpp" / "build" / "bin",
        home / "llama-cpp", home / "llama-cpp" / "models",
    ]
    if _is_windows():
        dirs += [
            Path(os.environ.get("LOCALAPPDATA") or home) / "llama.cpp",
            Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "llama.cpp",
        ]
        for letter in "CDEFG":
            root = Path(f"{letter}:/")
            try:
                if not root.exists():
                    continue
            except OSError:
                # A disconnected mapped drive or removed device raises instead
                # of returning False (Windows, e.g. WinError 55); skip it.
                continue
            dirs += [
                root / "llama-cpp", root / "llama-cpp" / "models",
                root / "llama.cpp", root / "llama.cpp" / "models",
            ]
    else:
        dirs += [
            BASE_DIR,
            home / ".local" / "bin",
            Path("/usr/local/bin"),
            Path("/opt/homebrew/bin"),
            Path("/usr/bin"),
        ]
    scan_dirs = llamacpp.get("scan_dirs") or []
    if isinstance(scan_dirs, str):
        scan_dirs = [part for part in scan_dirs.split(";") if part.strip()]
    dirs += [Path(str(folder)).expanduser() for folder in scan_dirs if str(folder).strip()]

    unique: list[Path] = []
    seen: set[str] = set()
    for folder in dirs:
        key = _path_key(folder)
        if key in seen:
            continue
        seen.add(key)
        unique.append(folder)
    return unique


def find_llamacpp_server() -> dict[str, Any]:
    """Locate a ``llama-server`` binary the user already has.

    Returns:
        ``found`` plus ``path`` and ``source`` (``configured``, ``path`` or
        ``detected``).
    """
    llamacpp = config.get("model", {}).get("llamacpp", {})
    configured = str(llamacpp.get("server_exe") or "").strip()
    if configured and Path(configured).expanduser().is_file():
        return {"found": True, "path": str(Path(configured).expanduser()), "source": "configured"}
    resolved = _resolve_binary_path(LLAMACPP_SERVER_EXE)
    if resolved:
        return {"found": True, "path": resolved, "source": "path"}
    for folder in _llamacpp_install_dirs():
        candidate = folder / LLAMACPP_SERVER_EXE
        if candidate.is_file():
            return {"found": True, "path": str(candidate), "source": "detected"}
    return {"found": False, "path": "", "source": ""}


def discover_llamacpp_launchers(extra_dirs: list[str | Path] | None = None) -> list[dict[str, Any]]:
    """Find launcher scripts that start ``llama-server`` and parse them.

    Args:
        extra_dirs: Additional folders to scan.

    Returns:
        Deduplicated profiles (same model, projector and context = one entry),
        each carrying its source script and any warnings.
    """
    folders = _llamacpp_install_dirs()
    for raw in extra_dirs or []:
        folders.append(Path(raw).expanduser())
    profiles: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    visited: set[str] = set()
    for folder in folders:
        key = _path_key(folder)
        if key in visited or not folder.is_dir():
            continue
        visited.add(key)
        try:
            scripts = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for script in scripts:
            if not script.is_file() or script.suffix.lower() not in LAUNCHER_SUFFIXES:
                continue
            for profile in parse_llamacpp_launcher(script):
                identity = (
                    _path_key(profile["model_path"]),
                    _path_key(profile["mmproj_path"] or ""),
                    str(profile.get("ctx") or ""),
                )
                if identity in seen:
                    continue
                seen.add(identity)
                profiles.append(profile)
    # The same model often appears in several launchers (a 64K coding mode and
    # a 32K vision mode, say). Label those by their difference so the list is
    # readable; the server alias stays the short name.
    counts: dict[str, int] = {}
    for profile in profiles:
        counts[profile["name"]] = counts.get(profile["name"], 0) + 1
    for profile in profiles:
        if counts.get(profile["name"], 0) <= 1:
            continue
        ctx = profile.get("ctx")
        ctx_label = f"{round(ctx / 1024)}K" if ctx else "default context"
        mode = "vision, " if profile.get("vision") else ""
        profile["name"] = f"{profile['name']} ({mode}{ctx_label})"
    for profile in profiles:
        warning = _context_warning(profile["model_path"], profile.get("ctx"))
        if warning:
            profile.setdefault("warnings", []).append(warning)
        profile["metadata"] = _model_metadata(profile["model_path"])
        profile["fit"] = estimate_model_fit(
            profile["model_path"],
            profile.get("mmproj_path"),
            profile.get("ctx"),
            profile.get("extra_args"),
        )
    return profiles


def _configured_local_model() -> dict[str, Any] | None:
    """Describe the model saved in settings, when its file is still present.

    Returns:
        A launcher-shaped profile, or ``None`` when nothing usable is saved.
    """
    llamacpp = config.get("model", {}).get("llamacpp", {}) or {}
    raw = str(llamacpp.get("gguf_path") or "").strip()
    if not raw:
        return None
    gguf = Path(raw).expanduser()
    if not gguf.is_file():
        return None
    mmproj = str(llamacpp.get("mmproj_path") or "").strip()
    name = str(llamacpp.get("gguf_name") or gguf.stem)
    return {
        "id": "configured",
        "name": name,
        "alias": name,
        "source": "config",
        "source_name": "Saved settings",
        "model_path": str(gguf),
        "mmproj_path": mmproj or None,
        "ctx": llamacpp.get("ctx"),
        "extra_args": str(llamacpp.get("extra_args") or ""),
        "server_exe": str(llamacpp.get("server_exe") or ""),
        "vision": bool(llamacpp.get("vision")) or bool(mmproj),
        "available": True,
        "warnings": [],
    }


def find_local_models(extra_dirs: list[str | Path] | None = None) -> list[dict[str, Any]]:
    """Models already on this machine, so setup can skip a multi-GB download.

    The model saved in settings comes first (using it changes nothing), then
    every usable launcher profile. Files that are gone are left out: offering a
    model that cannot load would only fail later at the server step.

    Args:
        extra_dirs: Additional folders to scan for launcher scripts.

    Returns:
        Launcher-shaped profiles, each with a ``fit`` estimate.
    """
    models: list[dict[str, Any]] = []
    configured = _configured_local_model()
    if configured is not None:
        models.append(configured)
    for profile in discover_llamacpp_launchers(extra_dirs):
        if not profile.get("available"):
            continue
        same = any(
            _path_key(model["model_path"]) == _path_key(profile["model_path"])
            and str(model.get("ctx") or "") == str(profile.get("ctx") or "")
            for model in models
        )
        if not same:
            models.append(profile)
    for model in models:
        if "fit" not in model:
            model["fit"] = estimate_model_fit(
                model["model_path"],
                model.get("mmproj_path"),
                model.get("ctx"),
                model.get("extra_args"),
            )
    return models


def _total_ram_mb() -> int:
    """Return installed physical memory in MiB (0 when unknown)."""
    try:
        import ctypes

        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys / (1024 * 1024))
    except Exception:
        pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size / (1024 * 1024))
    except (AttributeError, ValueError, OSError):
        return 0


def _gpu_inventory() -> list[dict[str, Any]]:
    """List NVIDIA GPUs and their total VRAM via ``nvidia-smi`` (empty if absent)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        for candidate in (
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
            r"C:\Windows\System32\nvidia-smi.exe",
        ):
            if Path(candidate).is_file():
                exe = candidate
                break
    if not exe:
        return []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    gpus: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        name, _, total = line.partition(",")
        try:
            vram = int(float(total.strip()))
        except ValueError:
            continue
        gpus.append({"name": name.strip(), "vram_mb": vram})
    return gpus


_HARDWARE_CACHE: dict[str, Any] | None = None
_HARDWARE_CACHE_AT = 0.0
_HARDWARE_TTL = 120.0


def hardware_info(refresh: bool = False) -> dict[str, Any]:
    """Report GPU VRAM and system RAM, cached for two minutes.

    Cached because it shells out to ``nvidia-smi`` and the Models page asks
    for it on every refresh.

    Args:
        refresh: Ignore the cache and re-detect.

    Returns:
        ``gpus``, ``vram_total_mb`` and ``ram_mb``.
    """
    global _HARDWARE_CACHE, _HARDWARE_CACHE_AT
    now = time.time()
    if not refresh and _HARDWARE_CACHE is not None and now - _HARDWARE_CACHE_AT < _HARDWARE_TTL:
        return _HARDWARE_CACHE
    gpus = _gpu_inventory()
    info = {
        "gpus": gpus,
        "vram_total_mb": sum(gpu["vram_mb"] for gpu in gpus),
        "ram_mb": _total_ram_mb(),
    }
    _HARDWARE_CACHE = info
    _HARDWARE_CACHE_AT = now
    return info


def suggested_video_frames() -> int:
    """Hardware-derived frame count for video analysis (1-5, never 0).

    More frames help a fast-changing clip, but each one costs a vision call,
    so a small machine gets fewer. The mapping is deliberately coarse:

    - With a GPU, by total VRAM: under 8 GB -> 1, 8-15 GB -> 2,
      16-31 GB -> 3, 32 GB and up -> 4.
    - Without a GPU, by system RAM: under 32 GB -> 1, 32-63 GB -> 2,
      64 GB and up -> 3 (a CPU-only setup is slower, so it tops out lower).

    Unknown hardware (0 MB) falls into the smallest bucket, so a failed probe
    never inflates a run.
    """
    hardware = hardware_info()
    try:
        vram_mb = int(hardware.get("vram_total_mb") or 0)
    except (TypeError, ValueError):
        vram_mb = 0
    if vram_mb > 0:
        if vram_mb < 8 * 1024:
            frames = 1
        elif vram_mb < 16 * 1024:
            frames = 2
        elif vram_mb < 32 * 1024:
            frames = 3
        else:
            frames = 4
    else:
        try:
            ram_mb = int(hardware.get("ram_mb") or 0)
        except (TypeError, ValueError):
            ram_mb = 0
        if ram_mb < 32 * 1024:
            frames = 1
        elif ram_mb < 64 * 1024:
            frames = 2
        else:
            frames = 3
    return max(1, min(5, frames))


def _gigabytes(megabytes: float) -> str:
    """Format MiB as a short GB string (``21.7 GB``)."""
    return f"{megabytes / 1024:.1f} GB"


def _round_seconds(seconds: float, step: int) -> int:
    """Round a duration to the nearest ``step`` seconds."""
    return int(round(seconds / step) * step)


def _half_minutes(seconds: float) -> float:
    """Round a duration to the nearest half minute."""
    return round(seconds / 30) / 2


def _speed_hint(level: str, weights_mb: float) -> str:
    """Rough per-asset time for a model of this size at this fit level.

    Calibrated against real runs on the reference laptop (RTX 5060 Laptop
    8 GB VRAM, 32 GB RAM):

    - 2026-12-20, 35B MoE vision (21.7 GB) at ``mixed``, 24 real files from
      ``D:\\TestFootages``: 51.3-383.7 s per asset, mean 152 s (61 min
      total). That is 2.4-17.7 s/GB, mean 7.0 s/GB - the ``mixed`` anchor.
    - 2026-12-18, same model, 26-file overlay batch: 84-114 s per asset.
    - 2026-12-18, 9B dense (5.7 GB) at ``gpu``, one document: 22.5 s.

    The batch is why ``mixed`` shows a mean with a spread instead of a single
    number: long videos reach 6+ minutes while short overlays stay near one,
    so a point estimate alone would be optimistic. It exists to stop someone
    picking a 20 GB model for a 500-file folder, so it only has to be the
    right order of magnitude.

    Args:
        level: Fit level from :func:`estimate_model_fit`.
        weights_mb: Model + projector size in MiB.

    Returns:
        A short hint such as ``"~15 s per asset"`` or
        ``"~2.5 min per asset (1-6.5 min)"``, or ``""`` when unknown.
    """
    if level not in ("gpu", "mixed", "cpu"):
        return ""
    gb = max(weights_mb, 1.0) / 1024.0
    if level == "mixed":
        # Seconds per GB of weights: measured mean, then the shortest and
        # longest asset of the 24-file batch (152, 51.3 and 383.7 s at
        # 21.7 GB). The floor keeps a tiny model from claiming sub-20 s.
        mean_s, low_s, high_s = (max(20.0, gb * f) for f in (7.0, 2.4, 17.7))
        if mean_s < 90:
            step = 5 if mean_s < 30 else 10
            return (
                f"~{_round_seconds(mean_s, step)} s per asset "
                f"({_round_seconds(low_s, step)}-{_round_seconds(high_s, step)} s)"
            )
        return (
            f"~{_half_minutes(mean_s):g} min per asset "
            f"({_half_minutes(low_s):g}-{_half_minutes(high_s):g} min)"
        )
    # ``gpu`` stays at 2.5 s/GB: the only GPU run (9B, 22.5 s for a document)
    # was prompt-bound, not weights-bound, and no image run exists, so a
    # higher factor would overfit one text measurement. It stays clearly
    # faster than ``mixed``. ``cpu`` is UNCALIBRATED - no measurement exists -
    # so its old factor is kept untouched.
    seconds = max(3.0, gb * 2.5) if level == "gpu" else max(20.0, gb * 8.0)
    if seconds < 90:
        step = 5 if seconds < 30 else 10
        return f"~{_round_seconds(seconds, step)} s per asset"
    return f"~{_half_minutes(seconds):g} min per asset"


# Bytes per KV-cache element for the cache types llama.cpp accepts.
_KV_CACHE_TYPE_BYTES: dict[str, float] = {
    "f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 1.0, "q4_0": 0.5,
}
_KV_CACHE_K_FLAGS = {"-ctk", "--cache-type-k"}
_KV_CACHE_V_FLAGS = {"-ctv", "--cache-type-v"}


def _kv_element_bytes(extra_args: str | None, flags: set[str]) -> float:
    """Bytes per KV element from ``-ctk`` / ``-ctv`` (f16 when unset or unknown)."""
    tokens = _split_command(extra_args or "")
    for index, token in enumerate(tokens):
        head, sep, tail = token.partition("=")
        if head.lower() not in flags:
            continue
        value = tail if sep else (tokens[index + 1] if index + 1 < len(tokens) else "")
        return _KV_CACHE_TYPE_BYTES.get(value.strip().lower(), 2.0)
    return 2.0


def _heuristic_kv_mb(ctx_tokens: int) -> float:
    """The size-only KV guess used when the GGUF header cannot be read.

    ~150 MB of KV cache per 8K tokens is a middle ground across model sizes
    and quantized cache flags; it only has to be the right order of magnitude.
    """
    return max(128.0, (ctx_tokens / 8192.0) * 150.0)


def _layer_kv_heads(head_count_kv: Any, layer: int, head_count: int) -> int:
    """KV heads for one layer, from a scalar or a per-layer array."""
    if isinstance(head_count_kv, list) and head_count_kv:
        value = head_count_kv[layer] if layer < len(head_count_kv) else head_count_kv[-1]
        try:
            return max(int(value), 0)
        except (TypeError, ValueError):
            return 0
    try:
        value = int(head_count_kv or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else head_count


def _metadata_kv_mb(info: dict[str, Any], ctx_tokens: int,
                    k_bytes: float, v_bytes: float) -> float | None:
    """KV-cache MiB from the model's own shapes, or None when metadata is incomplete."""
    layers = int(info.get("block_count") or 0)
    head_count = int(info.get("head_count") or 0)
    key_length = int(info.get("key_length") or 0)
    value_length = int(info.get("value_length") or 0)
    if not layers or not key_length or not value_length:
        return None
    head_count_kv = info.get("head_count_kv")
    interval = int(info.get("full_attention_interval") or 0)
    # Hybrid stacks (SSM/linear attention plus periodic full attention) keep a
    # KV cache only on the full-attention layers; the others hold a
    # constant-size recurrent state instead.
    positions = [
        layer for layer in range(layers)
        if interval <= 1 or (layer + 1) % interval == 0
    ] or list(range(layers))
    per_token = 0.0
    for position, layer in enumerate(positions):
        full_length_array = isinstance(head_count_kv, list) and len(head_count_kv) == layers
        kv_heads = _layer_kv_heads(head_count_kv, layer if full_length_array else position,
                                  head_count)
        per_token += kv_heads * key_length * k_bytes
        per_token += kv_heads * value_length * v_bytes
    if per_token <= 0:
        return None
    return per_token * ctx_tokens / (1024 * 1024)


def _fit_architecture_note(info: dict[str, Any]) -> str:
    """Name the architecture, and explain MoE sparsity when the model has it."""
    arch = str(info.get("architecture") or "")
    if not arch:
        return ""
    note = f" Architecture: {arch}."
    try:
        experts = int(info.get("expert_count") or 0)
        used = int(info.get("expert_used_count") or 0)
    except (TypeError, ValueError):
        return note
    if experts > 0 and 0 < used < experts:
        note += (
            f" It runs only {used} of {experts} experts per token, so it is "
            "faster than a dense model of this size."
        )
    return note


def _context_label(tokens: int) -> str:
    """Short context length for UI text: ``32768`` -> ``32K``."""
    if tokens >= 1024:
        value = tokens / 1024
        return f"{value:g}K" if value == int(value) else f"{value:.1f}K"
    return str(tokens)


def _model_metadata(path: str | Path) -> dict[str, Any] | None:
    """The GGUF header facts shown on a model row (``None`` when unreadable)."""
    info = gguf_model_info(path)
    if not info:
        return None
    return {
        "architecture": str(info.get("architecture") or ""),
        "expert_count": int(info.get("expert_count") or 0),
        "expert_used_count": int(info.get("expert_used_count") or 0),
        "context_length": int(info.get("context_length") or 0),
    }


def _context_warning(model_path: str | Path, ctx: int | None) -> str:
    """Warn when a launcher asks for more context than the model was trained for."""
    if not ctx:
        return ""
    trained = int(gguf_model_info(model_path).get("context_length") or 0)
    if trained and int(ctx) > trained:
        return (
            f"The launcher asks for {_context_label(int(ctx))} context but this "
            f"model was trained for {_context_label(trained)}."
        )
    return ""



def estimate_model_fit(gguf_path: str | Path, mmproj_path: str | Path | None = None,
                       ctx: int | None = None,
                       extra_args: str | None = None) -> dict[str, Any]:
    """Judge, before loading, whether a model is likely to run well here.

    Deliberately coarse: file size plus a context-proportional KV-cache
    allowance, compared against VRAM and RAM. When the GGUF header can be
    read, the KV cache comes from the model's own layer/head/embedding
    metadata (honouring ``-ctk`` / ``-ctv`` cache types) instead of a flat
    per-context guess. The result is advisory guidance, not a promise.

    Args:
        gguf_path: Model file.
        mmproj_path: Optional vision projector.
        ctx: Context size; defaults to the configured ``model.num_ctx``.
        extra_args: Extra ``llama-server`` flags, read for ``-ctk`` / ``-ctv``.

    Returns:
        ``level`` (``gpu`` / ``mixed`` / ``cpu`` / ``too_large`` / ``unknown``),
        ``message`` and the numbers behind it, in MiB.
    """
    try:
        model_mb = Path(gguf_path).stat().st_size / (1024 * 1024)
    except OSError:
        model_mb = 0.0
    mmproj_mb = 0.0
    if mmproj_path:
        try:
            mmproj_mb = Path(mmproj_path).stat().st_size / (1024 * 1024)
        except OSError:
            mmproj_mb = 0.0
    weights_mb = model_mb + mmproj_mb
    try:
        ctx_tokens = int(ctx or MODEL_NUM_CTX)
    except (TypeError, ValueError):
        ctx_tokens = 8192
    model_info = gguf_model_info(gguf_path)
    kv_mb = _metadata_kv_mb(
        model_info,
        ctx_tokens,
        _kv_element_bytes(extra_args, _KV_CACHE_K_FLAGS),
        _kv_element_bytes(extra_args, _KV_CACHE_V_FLAGS),
    )
    if kv_mb is None:
        kv_mb = _heuristic_kv_mb(ctx_tokens)
    required_mb = weights_mb + kv_mb
    arch_note = _fit_architecture_note(model_info)
    trained_ctx = int(model_info.get("context_length") or 0)
    try:
        requested_ctx = int(ctx or 0)
    except (TypeError, ValueError):
        requested_ctx = 0
    if requested_ctx and trained_ctx and requested_ctx > trained_ctx:
        arch_note += (
            f" The launcher asks for {_context_label(requested_ctx)} context but this "
            f"model was trained for {_context_label(trained_ctx)}."
        )

    hw = hardware_info()
    vram_mb = int(hw.get("vram_total_mb") or 0)
    ram_mb = int(hw.get("ram_mb") or 0)
    gpu_name = (hw.get("gpus") or [{}])[0].get("name", "")

    if weights_mb <= 0:
        level, message = "unknown", "Model file could not be measured."
    elif not vram_mb:
        level = "cpu"
        message = (
            f"No NVIDIA GPU detected, so this model ({_gigabytes(weights_mb)}) runs on the "
            f"CPU. It will work but be much slower.{arch_note}"
        )
    elif required_mb <= vram_mb * 0.85:
        level = "gpu"
        message = (
            f"Fits in {gpu_name or 'the GPU'} ({_gigabytes(vram_mb)} VRAM) with room for "
            f"the context window.{arch_note}"
        )
    elif weights_mb <= vram_mb + ram_mb * 0.55:
        level = "mixed"
        message = (
            f"Larger than {_gigabytes(vram_mb)} of VRAM, so it will use GPU + system RAM "
            f"({_gigabytes(weights_mb)} of weights). Expect slower answers.{arch_note}"
        )
    else:
        level = "too_large"
        message = (
            f"{_gigabytes(weights_mb)} of weights exceeds this machine's VRAM + RAM "
            f"({_gigabytes(vram_mb + ram_mb * 0.55)} usable). Loading will likely fail."
            f"{arch_note}"
        )
    return {
        "level": level,
        "message": message,
        "speed": _speed_hint(level, weights_mb),
        "model_mb": round(model_mb, 1),
        "mmproj_mb": round(mmproj_mb, 1),
        "kv_mb": round(kv_mb, 1),
        "required_mb": round(required_mb, 1),
        "vram_mb": vram_mb,
        "ram_mb": ram_mb,
    }


def configure_llamacpp_custom(
    gguf_path: str | Path,
    mmproj_path: str | Path | None = None,
    alias: str = "",
    *,
    ctx: int | None = None,
    extra_args: str | None = None,
    server_exe: str | Path | None = None,
    vision: bool | None = None,
    make_default: bool = True,
) -> dict[str, Any]:
    """Point the llama.cpp runtime at a model file the user already has.

    Unlike the setup wizard's catalog install, nothing is downloaded: the
    GGUF (and optional vision projector) must already exist on disk.

    Args:
        gguf_path: Path to a ``.gguf`` model file.
        mmproj_path: Optional multimodal projector; its presence marks the
            model as vision-capable.
        alias: Name the server advertises (defaults to the file stem).
        ctx: Context window size (``None`` keeps the configured default).
        extra_args: Extra ``llama-server`` flags (e.g. ``-ngl 99``).
        server_exe: Optional custom ``llama-server`` binary.
        vision: Explicit vision capability. ``None`` derives it from the
            projector; ``False`` forces text-only even when a projector is
            set, for models whose multimodal support is built in.
        make_default: Also select the model as the active text model.

    Returns:
        The ``model.llamacpp`` section that was persisted.

    Raises:
        ValueError: When a path does not exist or has the wrong type.
    """
    gguf = Path(gguf_path).expanduser()
    if not gguf.is_file() or gguf.suffix.lower() != ".gguf":
        raise ValueError(f"GGUF model not found: {gguf}")
    mmproj: Path | None = None
    if mmproj_path:
        mmproj = Path(mmproj_path).expanduser()
        if not mmproj.is_file():
            raise ValueError(f"Vision projector not found: {mmproj}")
    exe: Path | None = None
    if server_exe:
        exe = Path(server_exe).expanduser()
        if not exe.is_file():
            raise ValueError(f"llama-server not found: {exe}")
    if ctx is not None:
        try:
            ctx = int(ctx)
        except (TypeError, ValueError) as exc:
            raise ValueError("Context size must be a whole number") from exc
        if ctx < 512:
            raise ValueError("Context size must be at least 512")

    name = (alias or gguf.stem).strip() or gguf.stem
    target = config.setdefault("model", {}).setdefault("llamacpp", {})
    target.update({
        "base_url": target.get("base_url") or LLAMACPP_DEFAULT_URL,
        "gguf_name": name,
        "gguf_path": str(gguf),
        "mmproj_path": str(mmproj) if mmproj else "",
        "vision": (mmproj is not None) if vision is None else bool(vision),
    })
    for key, value in (("ctx", ctx), ("extra_args", extra_args), ("server_exe", exe)):
        if value:
            target[key] = str(value) if isinstance(value, Path) else value
        else:
            target.pop(key, None)

    providers = config["model"].setdefault("providers", {})
    pconf = providers.setdefault("llamacpp", {})
    models = pconf.setdefault("models", [])
    if name not in models:
        models.append(name)
    pconf["selected_model"] = name
    if make_default:
        config["model"]["name"] = name
        config["model"]["text_model"] = name
        config["model"]["last_provider"] = "llamacpp"
    save_config()
    return dict(target)


def llamacpp_status() -> dict[str, Any]:
    """Report whether the local server answers and who started it.

    ``owned`` is True only for a process this backend spawned, which is the
    only kind the app may stop or restart. ``local`` is False when the base URL
    points at another machine, where hardware and fit hints do not apply.
    """
    proc = _llamacpp_proc
    base_url = _llamacpp_base_url()
    return {
        "running": _llamacpp_server_running(),
        "owned": proc is not None and proc.poll() is None,
        "base_url": base_url,
        "local": _is_loopback_url(base_url),
    }


def _llamacpp_log_tail(max_chars: int = 2000) -> str:
    """Return the tail of the server log so a failed model load is diagnosable."""
    try:
        text = (Path(LOG_DIR) / "llamacpp_server.log").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return ""
    return text[-max_chars:]


def restart_llamacpp_server(timeout: int = 90) -> dict[str, Any]:
    """Restart the app-owned server so a newly configured model takes effect.

    A server started outside this app is never stopped: the result then says
    so and the user has to restart it themselves.

    Args:
        timeout: Seconds to wait for the server to answer after spawning.

    Returns:
        ``ok``, ``restarted``, ``foreign``, ``message`` and ``log_tail``
        (the server log tail when startup failed).
    """
    status = llamacpp_status()
    if status["running"] and not status["owned"]:
        return {
            "ok": False,
            "restarted": False,
            "foreign": True,
            "message": (
                "An externally started llama-server is running. Restart it "
                "yourself to load the new model."
            ),
            "log_tail": "",
        }
    stopped = stop_llamacpp_server()
    ok = ensure_llamacpp_server(timeout=timeout)
    return {
        "ok": ok,
        "restarted": stopped or ok,
        "foreign": False,
        "message": "Model loaded." if ok else "llama-server failed to start with this model.",
        "log_tail": "" if ok else _llamacpp_log_tail(),
    }


def probe_llamacpp_model(timeout: float = 120) -> dict[str, Any]:
    """Send one tiny JSON prompt to the running server and report the result.

    Cheap smoke test for an arbitrary GGUF: confirms the model answers and
    whether it can honour a JSON-only instruction, which the naming pipeline
    depends on.
    """
    base = _llamacpp_base_url().rstrip("/")
    model = str(config.get("model", {}).get("llamacpp", {}).get("gguf_name") or "")
    started = time.time()
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": 'Reply with exactly this JSON and nothing else: {"ok": true}',
        }],
        "temperature": 0,
        # Reasoning models spend tokens "thinking" before the answer, so a tiny
        # cap can end the turn with empty content.
        "max_tokens": 256,
        # The analysis pipeline needs a direct answer, so test with thinking off.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        resp = requests.post(
            f"{base}/chat/completions", json=payload, timeout=timeout,
        )
        if resp.status_code == 400:
            # Older builds reject chat_template_kwargs; retry with the plain body.
            payload.pop("chat_template_kwargs", None)
            resp = requests.post(
                f"{base}/chat/completions", json=payload, timeout=timeout,
            )
        resp.raise_for_status()
        message = resp.json()["choices"][0]["message"]
        content = str(message.get("content") or "")
        reasoning = str(message.get("reasoning_content") or "")
        latency_ms: int | None = int((time.time() - started) * 1000)
        json_valid = False
        try:
            json_valid = isinstance(json.loads(content), dict)
        except (TypeError, ValueError):
            json_valid = False
        return {
            "ok": True, "model": model, "json_valid": json_valid,
            "latency_ms": latency_ms, "reply": content or reasoning, "error": None,
        }
    except Exception as exc:
        return {
            "ok": False, "model": model, "json_valid": False,
            "latency_ms": None, "reply": "", "error": str(exc),
        }


def wait_for_llamacpp_service(timeout: int = 120) -> bool:
    """Poll the llama.cpp HTTP endpoint until it responds or timeout is reached.

    Args:
        timeout: Maximum seconds to wait.

    Returns:
        True if llama.cpp responded within the timeout.
    """
    import time
    url = f"{_llamacpp_base_url()}/models"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = requests.get(url, timeout=2)
            if resp.status_code == 200:
                return True
        except requests.ConnectionError:
            pass
        time.sleep(2)
    return False


def switch_ai_provider(new_provider: str) -> dict[str, Any]:
    """Switch the active local AI runtime and persist the choice.

    Args:
        new_provider: Provider name to switch to (only 'llamacpp' is supported).

    Returns:
        Dict with 'ok', 'message', and optionally 'require_download'.
    """
    global CURRENT_PROVIDER

    provider = get_provider(new_provider)

    CURRENT_PROVIDER = new_provider
    pconf = config.get("model", {}).get("providers", {}).get(new_provider, {})
    provider.model = pconf.get("selected_model", "") or (pconf.get("models") or [None])[0] or config["model"]["name"]

    config["model"]["last_provider"] = new_provider
    save_config()

    if new_provider == "llamacpp":
        env = check_environment()
        if not env["llamacpp_running"]:
            _h, _p = _llamacpp_host_port()
            return {"ok": False, "require_download": False,
                    "message": f"llama.cpp server is not running at {_h}:{_p}."}
        if not env["model_available"]:
            return {"ok": False, "require_download": False,
                    "message": "No vision model available. Load a vision GGUF in llama-server."}
        return {"ok": True, "message": "Switched to local llama.cpp."}

    return {"ok": False, "message": f"Unknown provider: {new_provider}"}


# -----------------------------------------------------------------------------
# 7. STAGING EXPORT / IMPORT
# -----------------------------------------------------------------------------

def _neutralize_csv_formula(value: str | None) -> str:
    """Neutralize spreadsheet formula-injection leading characters.

    Cells starting with ``=``, ``+``, ``-``, ``@`` (or a leading tab / CR)
    are interpreted as formulas by Excel/Sheets. Prefix a single quote so the
    value is treated as plain text.
    """
    if not value:
        return value or ""
    if value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_staging_csv(staged_assets: list[dict[str, Any]]) -> str:
    """Serialize staged assets to a CSV string for export.

    Args:
        staged_assets: List of staged asset dicts.

    Returns:
        CSV-formatted string with all asset fields.
    """
    import csv
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["original_name", "proposed_filename", "category", "tags", "summary", "original_path"])
    for a in staged_assets:
        writer.writerow([
            _neutralize_csv_formula(str(a.get("original_name", ""))),
            _neutralize_csv_formula(str(a.get("staged_name", ""))),
            _neutralize_csv_formula(str(a.get("category", ""))),
            _neutralize_csv_formula(", ".join(a.get("tags", []))),
            _neutralize_csv_formula(str(a.get("summary", ""))),
            # Trailing optional column: older 5-column importers ignore it,
            # and re-imports keep full-path identity (DESIGN.md rule 10).
            _neutralize_csv_formula(str(a.get("original_path", ""))),
        ])
    return output.getvalue()


def export_staging_json(staged_assets: list[dict[str, Any]]) -> str:
    """Serialize staged assets to a JSON string for export.

    Args:
        staged_assets: List of staged asset dicts.

    Returns:
        Pretty-printed JSON string.
    """
    clean = []
    for a in staged_assets:
        clean.append({
            "original_name": a.get("original_name", ""),
            "proposed_filename": a.get("staged_name", ""),
            "category": a.get("category", ""),
            "tags": a.get("tags", []),
            "summary": a.get("summary", ""),
        })
    return json.dumps(clean, indent=2)


def import_staging_csv(
    csv_string: str,
    allowed_categories: tuple[str, ...] | list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse a CSV string into staged asset dicts with category validation.

    Args:
        csv_string: CSV-formatted string with asset rows.
        allowed_categories: Valid category names for validation.

    Returns:
        A tuple of (assets_list, warnings_list) where warnings describe
        any category mismatches that fell back to 'uncategorized'.
    """
    import csv
    import io
    assets = []
    warnings = []
    reader = csv.DictReader(io.StringIO(csv_string))
    # A garbage/wrong-header CSV must not fabricate rows: require the column
    # the rest of the pipeline keys on, and report instead of guessing.
    if not reader.fieldnames or "original_name" not in reader.fieldnames:
        got = ",".join(reader.fieldnames or [])
        return [], [f"Invalid CSV header: expected an original_name column, got '{got}'"]
    allowed = set(allowed_categories)
    for row_num, row in enumerate(reader, start=2):
        tags_raw = row.get("tags", "")
        tags = [_neutralize_csv_formula(t.strip()) for t in tags_raw.split(",") if t.strip()]
        category = row.get("category", "").strip().lower().replace(" ", "_")
        safe_chars = [c for c in category if c.isalpha() or c.isdigit() or c in ("_", "-")]
        category = "".join(safe_chars).strip("_")
        if category and category not in allowed:
            warnings.append(f"Row {row_num}: unknown category '{category}' → fallback to 'uncategorized'")
            category = "uncategorized"
        if not category:
            category = "uncategorized"
        original_name = _neutralize_csv_formula(str(row.get("original_name") or "")).strip()
        if not original_name:
            warnings.append(f"Row {row_num}: missing original_name - skipped")
            continue
        proposed = _neutralize_csv_formula(str(row.get("proposed_filename", "")))
        if proposed and any(ch in proposed for ch in ('/', '\\', '\x00')):
            warnings.append(f"Row {row_num}: proposed_filename '{proposed}' contains path separators — cleared")
            proposed = ""
        assets.append({
            "original_name": original_name,
            # Optional column (absent in legacy 5-column CSVs -> "").
            "original_path": _neutralize_csv_formula(str(row.get("original_path") or "")).strip(),
            "staged_name": proposed,
            "category": category,
            "tags": tags,
            "summary": _neutralize_csv_formula(str(row.get("summary", ""))),
        })
    return assets, warnings

"""Minimal GGUF header metadata for the model-fit estimate.

Only the metadata key/value section of the header is read. Tensor descriptors
and tensor data are never touched, so asking about a 20 GB model costs the same
few megabytes of I/O as a small one.

Every failure mode (not a GGUF, truncated header, unknown value type, absurd
lengths) returns an empty mapping instead of raising: the fit estimate is
advisory UI guidance and must never break model discovery.
"""

from __future__ import annotations

import struct
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

_GGUF_MAGIC = b"GGUF"
# The metadata section of real models is a few megabytes at most; the cap keeps
# a corrupt header from turning into a huge allocation or a long read.
_MAX_METADATA_BYTES = 64 * 1024 * 1024
_MAX_ARRAY_ITEMS = 10_000_000
_MAX_VALUE_DEPTH = 8
_SKIP_BUFFER_BYTES = 256 * 1024

_TYPE_STRING = 8
_TYPE_ARRAY = 9

# GGUF metadata value type -> little-endian struct format. Types 8 (string)
# and 9 (array) carry a length and are handled separately.
_SCALAR_FORMATS: dict[int, str] = {
    0: "B",   # uint8
    1: "b",   # int8
    2: "H",   # uint16
    3: "h",   # int16
    4: "I",   # uint32
    5: "i",   # int32
    6: "f",   # float32
    7: "?",   # bool
    10: "Q",  # uint64
    11: "q",  # int64
    12: "d",  # float64
}

# The only metadata keys the fit estimate reads, matched per architecture.
_MODEL_METADATA_SUFFIXES = (
    "block_count",
    "attention.head_count",
    "attention.head_count_kv",
    "attention.key_length",
    "attention.value_length",
    "embedding_length",
    "expert_count",
    "expert_used_count",
    "context_length",
    "full_attention_interval",
)


def _is_model_metadata(key: str) -> bool:
    """Return True for a metadata key the fit estimate can use."""
    if key == "general.architecture":
        return True
    return any(key.endswith("." + suffix) for suffix in _MODEL_METADATA_SUFFIXES)


class _GgufError(Exception):
    """Malformed, truncated or unreasonably large GGUF data."""


class _HeaderReader:
    """Read header fields while enforcing the metadata-size budget."""

    def __init__(self, handle: BinaryIO, wide: bool):
        self._handle = handle
        self._remaining = _MAX_METADATA_BYTES
        # Read-ahead buffer: values are skipped often enough that one read per
        # string would dominate the cost of a 20 GB model's header.
        self._buffer = b""
        self._offset = 0
        # GGUF v2+ uses uint64 lengths; v1 used uint32.
        self._wide = wide

    def _buffered(self) -> int:
        return len(self._buffer) - self._offset

    def _fill(self, size: int) -> None:
        while self._buffered() < size:
            if self._offset:
                self._buffer = self._buffer[self._offset:]
                self._offset = 0
            chunk = self._handle.read(max(_SKIP_BUFFER_BYTES, size - len(self._buffer)))
            if not chunk:
                raise _GgufError("truncated header")
            self._buffer += chunk

    def _read(self, size: int) -> bytes:
        if size < 0 or size > self._remaining:
            raise _GgufError("metadata section too large")
        self._fill(size)
        start = self._offset
        self._offset += size
        self._remaining -= size
        return self._buffer[start:self._offset]

    def _skip(self, size: int) -> None:
        """Consume ``size`` bytes without materialising them."""
        if size < 0 or size > self._remaining:
            raise _GgufError("metadata section too large")
        buffered = min(size, self._buffered())
        self._offset += buffered
        size -= buffered
        self._remaining -= buffered
        while size:
            chunk = self._handle.read(min(size, _SKIP_BUFFER_BYTES))
            if not chunk:
                raise _GgufError("truncated header")
            size -= len(chunk)
            self._remaining -= len(chunk)

    def scalar(self, fmt: str) -> Any:
        return struct.unpack("<" + fmt, self._read(struct.calcsize("<" + fmt)))[0]

    def count(self) -> int:
        return self.scalar("Q" if self._wide else "I")

    def string(self, keep: bool = True) -> str | None:
        length = self.count()
        if length > self._remaining:
            raise _GgufError("string longer than the metadata budget")
        data = self._read(length)
        return data.decode("utf-8", errors="replace") if keep else None

    def value(self, value_type: int, depth: int = 0, keep: bool = True) -> Any:
        if depth > _MAX_VALUE_DEPTH:
            raise _GgufError("metadata nested too deeply")
        if value_type == _TYPE_STRING:
            return self.string(keep)
        if value_type == _TYPE_ARRAY:
            item_type = self.scalar("I")
            count = self.count()
            if count > _MAX_ARRAY_ITEMS:
                raise _GgufError("array too large")
            if not keep:
                self._skip_items(item_type, count, depth)
                return None
            return [self.value(item_type, depth + 1) for _ in range(count)]
        fmt = _SCALAR_FORMATS.get(value_type)
        if fmt is None:
            raise _GgufError(f"unknown metadata value type {value_type}")
        return self.scalar(fmt)

    def _skip_strings(self, count: int) -> None:
        """Skip ``count`` length-prefixed strings through the shared buffer."""
        width = 8 if self._wide else 4
        fmt = "<Q" if self._wide else "<I"
        for _ in range(count):
            length = struct.unpack(fmt, self._read(width))[0]
            self._skip(length)

    def _skip_items(self, item_type: int, count: int, depth: int) -> None:
        """Advance past ``count`` array items without materialising them."""
        fmt = _SCALAR_FORMATS.get(item_type)
        if fmt is not None:
            self._skip(struct.calcsize("<" + fmt) * count)
            return
        if item_type == _TYPE_STRING:
            self._skip_strings(count)
            return
        if item_type == _TYPE_ARRAY:
            for _ in range(count):
                self.value(item_type, depth + 1, keep=False)
            return
        raise _GgufError(f"unknown metadata value type {item_type}")


def _read_metadata(path: str | Path,
                   keep: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """Read a GGUF header's metadata, optionally skipping unwanted values.

    Args:
        path: GGUF file to inspect.
        keep: Predicate over metadata keys. Values of rejected keys are still
            walked (the section has no index) but not decoded or stored, which
            matters for the tokenizer tables of a real model. ``None`` keeps
            everything.

    Returns:
        The kept metadata mapping, or ``{}`` when the file is missing, not a
        GGUF, truncated, or otherwise unreadable.
    """
    try:
        with Path(path).open("rb") as handle:
            if handle.read(4) != _GGUF_MAGIC:
                return {}
            raw_version = handle.read(4)
            if len(raw_version) != 4:
                return {}
            version = struct.unpack("<I", raw_version)[0]
            if version < 1 or version > 3:
                return {}
            reader = _HeaderReader(handle, wide=version >= 2)
            reader.count()  # tensor count: not needed, but part of the header
            kv_count = reader.count()
            if kv_count > _MAX_ARRAY_ITEMS:
                return {}
            metadata: dict[str, Any] = {}
            for _ in range(kv_count):
                key = reader.string()
                wanted = keep is None or keep(key)
                value = reader.value(reader.scalar("I"), keep=wanted)
                if wanted:
                    metadata[key] = value
            return metadata
    except (_GgufError, OSError, struct.error, ValueError):
        return {}


def read_gguf_metadata(path: str | Path) -> dict[str, Any]:
    """Return a GGUF file's metadata key/value pairs.

    Reads the header only: magic, version, tensor count, metadata count and
    the metadata pairs themselves. Tensor descriptors and tensor data are
    never read.

    Args:
        path: GGUF file to inspect.

    Returns:
        The metadata mapping, or ``{}`` when the file is missing, not a GGUF,
        truncated, or otherwise unreadable.
    """
    return _read_metadata(path)


def _as_int(value: Any) -> int:
    """Coerce a metadata scalar to a non-negative int (0 when unusable)."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return max(int(value), 0)
    return 0


def _as_kv_heads(value: Any) -> int | list[int] | None:
    """Normalise ``attention.head_count_kv``: a scalar or a per-layer array."""
    if isinstance(value, list):
        layers = [_as_int(item) for item in value]
        return layers or None
    scalar = _as_int(value)
    return scalar or None


def summarize_gguf_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Extract the architecture facts the fit estimate needs.

    Args:
        metadata: Raw mapping from :func:`read_gguf_metadata`.

    Returns:
        ``architecture`` plus whichever of ``block_count``, ``head_count``,
        ``head_count_kv``, ``key_length``, ``value_length``,
        ``embedding_length``, ``expert_count``, ``expert_used_count``,
        ``context_length`` and ``full_attention_interval`` the file actually
        declares. Empty when the file names no architecture.
    """
    arch = str(metadata.get("general.architecture") or "").strip()
    if not arch:
        return {}

    def _field(name: str) -> int:
        return _as_int(metadata.get(f"{arch}.{name}"))

    head_count = _field("attention.head_count")
    embedding_length = _field("embedding_length")
    key_length = _field("attention.key_length")
    value_length = _field("attention.value_length")
    # Some architectures omit the explicit head dimensions; derive them.
    if not key_length and head_count and embedding_length:
        key_length = embedding_length // head_count
    if not value_length and head_count and embedding_length:
        value_length = embedding_length // head_count

    info: dict[str, Any] = {"architecture": arch}
    for name, value in (
        ("block_count", _field("block_count")),
        ("head_count", head_count),
        ("head_count_kv", _as_kv_heads(metadata.get(f"{arch}.attention.head_count_kv"))),
        ("key_length", key_length),
        ("value_length", value_length),
        ("embedding_length", embedding_length),
        ("expert_count", _field("expert_count")),
        ("expert_used_count", _field("expert_used_count")),
        ("context_length", _field("context_length")),
        # Hybrid attention stacks (SSM/linear layers plus periodic full
        # attention) only keep a KV cache on the full-attention layers.
        ("full_attention_interval", _field("full_attention_interval")),
    ):
        if value:
            info[name] = value
    return info


# Parsed header summaries keyed by (path, size, mtime_ns). Bounded so a folder
# of hundreds of GGUFs cannot grow it forever.
_INFO_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_INFO_CACHE_LOCK = threading.Lock()
_INFO_CACHE_MAX = 256


def gguf_model_info(path: str | Path) -> dict[str, Any]:
    """Read a GGUF file and return its architecture summary.

    Only the handful of metadata keys the summary needs are materialised;
    tokenizer tables are walked but never decoded.

    The header read costs ~0.2 s on a real model, and the Models page asks for
    the same files on every poll, so results are cached in memory keyed by
    ``(path, size, mtime)``: a changed file is re-read, an unchanged one is
    free. Tensor data is never read either way.

    Args:
        path: GGUF file to inspect.

    Returns:
        The mapping from :func:`summarize_gguf_metadata`.
    """
    try:
        stat = Path(path).stat()
    except OSError:
        return summarize_gguf_metadata(_read_metadata(path, _is_model_metadata))
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    with _INFO_CACHE_LOCK:
        cached = _INFO_CACHE.get(key)
    if cached is not None:
        return dict(cached)
    info = summarize_gguf_metadata(_read_metadata(path, _is_model_metadata))
    with _INFO_CACHE_LOCK:
        if len(_INFO_CACHE) >= _INFO_CACHE_MAX:
            _INFO_CACHE.pop(next(iter(_INFO_CACHE)))
        _INFO_CACHE[key] = dict(info)
    return info

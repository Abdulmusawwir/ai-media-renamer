"""AI provider layer: response schema, provider classes, registry and entry points.

Leaf module of the engine package split. Settings-derived values (provider
settings, model ids, the active prompt, the request timeout) arrive as explicit
parameters, and the provider registry lives here because register/get/list all
operate on it. The facade pushes the configured default text model through
:func:`set_default_text_model` so directly constructed providers match the
active configuration.

Re-exported from the engine facade so existing callers and tests keep working.
"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import openai
from pydantic import BaseModel, ValidationError

# -----------------------------------------------------------------------------
# RESPONSE SCHEMA & PARSING
# -----------------------------------------------------------------------------


class AssetAnalysisResponse(BaseModel):
    """Structured Pydantic model for AI analysis responses.

    Defines the expected JSON schema returned by all AI providers.
    Used for validation, retry logic, and optional provider-level
    structured output (response_format).
    """

    new_filename: str
    suggested_category: str
    overall_visual_summary: str
    tags: list[str]
    topic: str = ""
    description: str = ""


def _parse_ai_response(raw_text: str) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Parse, validate, and extract JSON from an AI model's raw text response.

    Uses Pydantic validation against AssetAnalysisResponse when possible.
    Falls back to raw JSON parsing if the response doesn't match the schema
    (e.g. partial responses from tests or incomplete model outputs).

    Args:
        raw_text: Raw text returned by the AI model.

    Returns:
        A tuple of (parsed_dict, error_type, error_detail). On success,
        error_type and error_detail are None. On failure, parsed_dict is None.
    """
    import re

    clean_res = raw_text.strip()
    if not clean_res:
        return None, 'empty_response', 'Model returned an empty response'

    candidates: list[str] = []

    if clean_res.startswith("```json"):
        candidates.append(clean_res.split("```json")[1].split("```")[0].strip())
    elif clean_res.startswith("```"):
        candidates.append(clean_res.split("```")[1].split("```")[0].strip())

    candidates.append(clean_res)

    json_block = re.search(r"\{[\s\S]*\}", clean_res)
    if json_block and json_block.group(0) not in candidates:
        candidates.append(json_block.group(0))

    for candidate in candidates:
        try:
            raw_dict = json.loads(candidate)
            if not isinstance(raw_dict, dict):
                continue
            try:
                validated = AssetAnalysisResponse.model_validate(raw_dict)
                return validated.model_dump(), None, None
            except ValidationError:
                return raw_dict, None, None
        except json.JSONDecodeError:
            continue

    try:
        raw_dict = json.loads(clean_res)
        if not isinstance(raw_dict, dict):
            return None, 'json_parse_error', 'Model response was not a JSON object'
        return raw_dict, None, None
    except json.JSONDecodeError as exc:
        return None, 'json_parse_error', f'JSON decode failed: {exc}'


# -----------------------------------------------------------------------------
# AI PROVIDERS (Abstract base + implementations)
# -----------------------------------------------------------------------------

VISION_MODEL_PREFIXES = {
    "llava", "bakllava", "qwen2.5vl", "qwen2.5-vl", "qwen2-vl", "qwen3-vl",
    "minicpm", "cogvlm", "moondream",
    "yi-vl", "gemma3", "xclip", "llama3.2-vision", "llama3.2-11b-vision",
    "llama3.2-90b-vision", "pixtral",
}

# Text model a directly constructed provider starts with. The facade keeps it
# in sync with the configured ``model.text_model`` via set_default_text_model.
DEFAULT_TEXT_MODEL = ""

# Optional config key ``model.llamacpp.request_timeout_s`` bounds every HTTP
# request the OpenAI client makes. The default is deliberately generous: a 70B
# model on CPU can legitimately take many minutes per asset, while a hung
# server is still cut off instead of blocking a worker forever.
DEFAULT_REQUEST_TIMEOUT_S = 900.0


def _coerce_timeout(raw: Any) -> float:
    """Return a usable per-request timeout in seconds.

    The facade reads ``model.llamacpp.request_timeout_s``; anything missing or
    nonsensical falls back to the generous default (a 70B on CPU can take
    minutes per asset, while a hung server is still bounded).
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_REQUEST_TIMEOUT_S
    return value if value > 0 else DEFAULT_REQUEST_TIMEOUT_S


def _is_timeout_error(exc: Exception) -> bool:
    """Return True for SDK/builtin timeout errors (and timeout-worded messages)."""
    if isinstance(exc, (openai.APITimeoutError, TimeoutError)):
        return True
    text = str(exc).lower()
    return "timeout" in text or "timed out" in text


def _timeout_detail(seconds: float) -> str:
    """Readable timeout detail naming the limit in force for this request."""
    return (
        f"The AI request timed out after {seconds:g} seconds. The local model may "
        "still be loading, or the server may be stuck; raise "
        "model.llamacpp.request_timeout_s if a large model legitimately needs longer."
    )


def set_default_text_model(name: str) -> str:
    """Set the text model new provider instances default to.

    Called by the ``engine`` facade on import and after every
    ``reload_config()``.

    Args:
        name: Configured text model id.

    Returns:
        The previous default, so callers (tests) can restore it.
    """
    global DEFAULT_TEXT_MODEL
    previous = DEFAULT_TEXT_MODEL
    DEFAULT_TEXT_MODEL = name
    return previous


def _is_vision_model(name: str) -> bool:
    """Check if a model name matches a known vision-capable model prefix.

    Args:
        name: Model name string to check.

    Returns:
        True if the name starts with a recognized vision model prefix.
    """
    name_lower = name.lower().replace(":", "-")
    for prefix in VISION_MODEL_PREFIXES:
        if name_lower.startswith(prefix.lower()):
            return True
    return False


class AIProvider(ABC):
    def __init__(self, text_model: str | None = None) -> None:
        """Initialize default model, text model, and API key slots.

        Args:
            text_model: Text model id; the configured default when omitted.
        """
        self._model = ""
        self._api_key = ""
        self.text_model = DEFAULT_TEXT_MODEL if text_model is None else text_model
        # Prompt template used by analyze_text; the entry point sets it.
        self.active_prompt = ""
        # Set by get_provider so API keys reach the facade's redaction registry.
        self._secret_registrar: Callable[[str], None] | None = None

    @abstractmethod
    def analyze(self, base64_img: str | list[str], verbose: bool = False,
                prompt_override: str | None = None) -> dict[str, Any]:
        ...

    def analyze_text(self, text_content: str, verbose: bool = False) -> dict[str, Any]:
        """Analyze text content from a document file.

        Default implementation sends the text as a prompt without images.
        Subclasses may override for provider-specific text handling.

        Args:
            text_content: Extracted text from the document.
            verbose: If True, include raw response in error details.

        Returns:
            Result dict with parsed data or error information.
        """
        prompt = f"Document content:\n\n{text_content[:8000]}\n\n---\n\n{self.active_prompt}"
        return self._analyze_prompt_only(prompt, verbose)

    def _analyze_prompt_only(self, prompt: str, verbose: bool = False) -> dict[str, Any]:
        """Send a text-only prompt to the model (no images).

        Subclasses should override this for provider-specific API calls.

        Args:
            prompt: Full prompt text to send.
            verbose: If True, include raw response in error details.

        Returns:
            Result dict with parsed data or error information.
        """
        result: dict[str, Any] = {'ok': False, 'data': None, 'error': 'unsupported',
                                  'detail': 'Text analysis not supported by this provider', 'raw_response': None}
        return result

    @abstractmethod
    def health_check(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def available_models(self) -> list[str]:
        ...

    @property
    def model(self) -> str:
        """Return the current model name."""
        return self._model

    @model.setter
    def model(self, value: str) -> None:
        """Set the model name."""
        self._model = value

    @property
    def api_key(self) -> str:
        """Return the current API key."""
        return self._api_key

    @api_key.setter
    def api_key(self, value: str) -> None:
        """Set the API key."""
        self._api_key = value
        if value and self._secret_registrar is not None:
            self._secret_registrar(value)

    def _parse_and_validate(self, raw_text: str) -> dict[str, Any]:
        """Parse raw AI text and validate required response keys.

        Args:
            raw_text: Raw text response from the AI model.

        Returns:
            Result dict with keys 'ok', 'data', 'error', 'detail', 'raw_response'.
        """
        result = {'ok': False, 'data': None, 'error': None, 'detail': None, 'raw_response': raw_text}
        parsed, error_type, detail = _parse_ai_response(raw_text)
        if error_type:
            result['error'] = error_type
            result['detail'] = detail
            return result
        if 'new_filename' not in parsed:
            result['error'] = 'missing_keys'
            result['detail'] = "Response JSON is missing required key 'new_filename'"
            return result
        if 'tags' in parsed and not isinstance(parsed['tags'], list):
            result['error'] = 'invalid_tags'
            result['detail'] = "Response field 'tags' must be a list"
            return result
        result['ok'] = True
        result['data'] = parsed
        return result


VISION_UNSUPPORTED_DETAIL = (
    "This model cannot read images. Pick a model with a Vision badge in Models, "
    "or use this model for documents and audio only."
)

# Server messages that mean "this model has no vision", not "this request shape
# is wrong": a multi-image request must never be retried for those.
_VISION_REFUSAL_HINTS = (
    "image input is not supported",
    "mmproj",
    "does not support image",
    "not a multimodal",
)


def _normalize_images(base64_img: str | list[str]) -> list[str]:
    """Return the requested images as a non-empty list (strings stay strings)."""
    if isinstance(base64_img, str):
        return [base64_img]
    return [image for image in base64_img if image]


def _image_content_parts(images: list[str]) -> list[dict[str, Any]]:
    """Build one OpenAI ``image_url`` content part per base64 image."""
    return [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image}"}}
        for image in images
    ]


def _is_multi_image_rejection(exc: Exception) -> bool:
    """Return True when a server rejected the multi-image request shape.

    Only a 400/422 about the content or image parts qualifies: older builds
    accept a single image but refuse several. A vision refusal (no projector,
    text-only model) is explicitly excluded - retrying with one frame cannot
    help and would waste the user's time.
    """
    if getattr(exc, "status_code", None) not in (400, 422):
        return False
    text = str(exc).lower()
    if any(hint in text for hint in _VISION_REFUSAL_HINTS):
        return False
    return any(hint in text for hint in ("content", "image", "invalid", "multipart"))


class OpenAIProvider(AIProvider):
    def __init__(self, base_url: str | None = None,
                 models: list[str] | None = None,
                 text_model: str | None = None,
                 timeout: float | None = None) -> None:
        """Initialize OpenAI provider with optional base URL override.

        Args:
            base_url: Custom API base URL, or None for the default OpenAI endpoint.
            models: Model ids this provider advertises.
            text_model: Text model id; the configured default when omitted.
            timeout: Per-request timeout in seconds; the facade passes the
                configured value, the default applies when omitted.
        """
        super().__init__(text_model=text_model)
        self._base_url = base_url
        self._models = list(models or [])
        self._timeout = _coerce_timeout(timeout)

    def _make_client(self) -> Any:
        """Create and return an OpenAI client instance.

        Returns:
            Configured openai.OpenAI client.
        """
        kwargs = {"api_key": self._api_key}
        if self._base_url:
            kwargs["base_url"] = self._base_url
        # Bounds worst-case latency: local llama.cpp is the only backend, so a
        # dead/unreachable server must fail fast (the SDK's default retries with
        # exponential backoff would otherwise hang callers like /api/models for
        # minutes). Completions get a generous ceiling for slow local inference
        # (``model.llamacpp.request_timeout_s``, default 900 s);
        # ``available_models`` relies on the no-retry setting to return [] quickly.
        kwargs["timeout"] = self._timeout
        kwargs["max_retries"] = 0
        return openai.OpenAI(**kwargs)

    def _request_completion(self, client: Any, model_name: str, messages: list[dict[str, Any]],
                            max_tokens: int = 2048) -> Any:
        """Run a chat-completions call, tolerating servers that reject strict ``json_schema``.

        Some local OpenAI-compatible servers (notably older ``llama-server``
        llama.cpp builds, which historically answered 400 "Either json_schema or
        grammar can be specified, but not both", and others that do not fully
        implement OpenAI Structured Outputs) reject ``response_format`` with a 400.
        On such a 400 this retries once WITHOUT ``response_format`` and relies on
        the prompt's JSON instruction + ``_parse_and_validate`` to enforce shape.

        Args:
            client: OpenAPI ``OpenAI`` client instance.
            model_name: Model id the server has loaded.
            messages: Chat messages list.
            max_tokens: Completion budget.

        Returns:
            The chat-completions response object.
        """
        fmt = {
            "type": "json_schema",
            "json_schema": {
                "name": "asset_analysis",
                "strict": True,
                "schema": AssetAnalysisResponse.model_json_schema(),
            },
        }
        try:
            response = client.chat.completions.create(
                model=model_name, messages=messages, response_format=fmt,
                max_tokens=max_tokens)
        except openai.BadRequestError as exc:
            if getattr(exc, "status_code", None) == 400:
                response = client.chat.completions.create(
                    model=model_name, messages=messages, max_tokens=max_tokens)
            else:
                raise
        return self._ensure_visible_content(
            client, model_name, messages, max_tokens, response)

    @staticmethod
    def _finish_reason(response: Any) -> str:
        """Return the first choice's ``finish_reason`` (``""`` when absent)."""
        try:
            return str(response.choices[0].finish_reason or "")
        except (AttributeError, IndexError, TypeError):
            return ""

    def _retry_if_truncated(self, client: Any, model_name: str,
                            messages: list[dict[str, Any]], max_tokens: int,
                            response: Any) -> Any:
        """Retry once with a larger budget when the answer was cut off.

        A verbose model (or one that thinks before answering) can exhaust
        ``max_tokens`` mid-JSON, which surfaces as an unhelpful parse error.
        ``finish_reason == "length"`` says so explicitly, so ask again with
        double the room.

        Args:
            client: OpenAI client instance.
            model_name: Model id the server has loaded.
            messages: Chat messages list.
            max_tokens: The budget that was exhausted.
            response: The truncated completion.

        Returns:
            The original response, or a complete retry.
        """
        if self._finish_reason(response) != "length":
            return response
        bigger = min(max_tokens * 2, 8192)
        if bigger <= max_tokens:
            return response
        try:
            retry = client.chat.completions.create(
                model=model_name, messages=messages, max_tokens=bigger,
            )
        except Exception:
            return response
        retry_content, _ = self._message_text(retry)
        return retry if retry_content.strip() else response

    @staticmethod
    def _message_text(response: Any) -> tuple[str, str]:
        """Return ``(content, reasoning)`` for the first choice of a completion."""
        try:
            message = response.choices[0].message
        except (AttributeError, IndexError, TypeError):
            return "", ""
        content = getattr(message, "content", None)
        reasoning = getattr(message, "reasoning_content", None)
        return (
            content if isinstance(content, str) else ("" if content is None else str(content)),
            reasoning if isinstance(reasoning, str) else "",
        )

    def _ensure_visible_content(self, client: Any, model_name: str,
                                messages: list[dict[str, Any]], max_tokens: int,
                                response: Any) -> Any:
        """Retry once with thinking disabled when a reasoning model answers with no text.

        Qwen3.x and similar models spend the token budget in a separate
        reasoning channel, so a successful response can carry empty
        ``content``. llama.cpp accepts ``chat_template_kwargs`` per request;
        servers that reject the field keep the original response. When nothing
        visible comes back at all, the error says so instead of leaving the
        caller with an empty string.

        Args:
            client: OpenAI client instance.
            model_name: Model id the server has loaded.
            messages: Chat messages list.
            max_tokens: Completion budget.
            response: The completion to inspect.

        Returns:
            The original response, or a retry whose content is non-empty.

        Raises:
            RuntimeError: When neither attempt produced visible text.
        """
        content, reasoning = self._message_text(response)
        if content.strip():
            return response
        if reasoning.strip():
            try:
                retry = client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    max_tokens=max_tokens,
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                )
            except Exception:
                return response
            retry_content, _ = self._message_text(retry)
            if retry_content.strip():
                return retry
            return response
        raise RuntimeError(
            "The model returned an empty reply. It may have spent its whole "
            "token budget thinking, or the model failed to load correctly."
        )

    # Validation failures a second, corrective request can plausibly fix. API
    # errors, empty replies and vision refusals are NOT repaired here: the
    # server-side retry and the error mapping already handle those.
    REPAIRABLE_ERRORS = frozenset({"json_parse_error", "missing_keys"})

    @staticmethod
    def _repair_instruction(error: str, detail: str | None) -> str:
        """Short corrective message quoting why the previous reply was unusable."""
        reason = detail or error
        keys = ", ".join(AssetAnalysisResponse.model_fields)
        return (
            f"Your previous reply could not be used: {reason}. "
            "Reply again with ONLY the JSON object - no prose, no explanation "
            f"and no code fence. Include every key: {keys}."
        )

    def _analyze_messages(self, client: Any, model_name: str,
                          messages: list[dict[str, Any]],
                          max_tokens: int = 2048) -> dict[str, Any]:
        """Complete, validate, and repair a malformed JSON answer once.

        When validation fails with a repairable error (bad JSON or missing
        keys) the conversation so far is resent with the unusable assistant
        reply and a short repair instruction appended. The messages list is
        reused as-is, so an image is never sent twice. At most ONE repair
        request is made; if it also fails, its error result is returned.

        Args:
            client: OpenAI client instance.
            model_name: Model id the server has loaded.
            messages: Chat messages list.
            max_tokens: Completion budget.

        Returns:
            Result dict with keys 'ok', 'data', 'error', 'detail', 'raw_response'.
        """
        response = self._request_completion(client, model_name, messages, max_tokens)
        # A verbose or thinking model can exhaust the budget mid-JSON; ask once
        # with more room before validating (finish_reason says it explicitly).
        response = self._retry_if_truncated(client, model_name, messages, max_tokens, response)
        content, reasoning = self._message_text(response)
        text = content or reasoning
        result = self._parse_and_validate(text)
        if result["ok"] or result["error"] not in self.REPAIRABLE_ERRORS:
            return result
        repair_messages = [
            *messages,
            {"role": "assistant", "content": text},
            {"role": "user", "content": self._repair_instruction(
                result["error"], result["detail"])},
        ]
        try:
            repaired = client.chat.completions.create(
                model=model_name, messages=repair_messages, max_tokens=max_tokens)
        except Exception:
            return result
        repaired_content, repaired_reasoning = self._message_text(repaired)
        return self._parse_and_validate(repaired_content or repaired_reasoning)

    def _analyze_with_image_fallback(self, client: Any, model_name: str, prompt: str,
                                     images: list[str]) -> dict[str, Any]:
        """Analyze the frames, retrying once with the first frame if rejected.

        llama.cpp with an mmproj projector accepts several image parts in one
        message. Older builds or models may reject that shape with a 400/422
        about the content; those get exactly ONE retry carrying only the first
        frame, so the old single-image path still works. Any other failure
        (including a vision refusal) propagates unchanged.

        Args:
            client: OpenAI client instance.
            model_name: Model id the server has loaded.
            prompt: Prompt text (unchanged for both attempts).
            images: Base64 JPEG frames, first frame is the fallback.

        Returns:
            Result dict from ``_analyze_messages``.
        """
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                *_image_content_parts(images),
            ],
        }]
        try:
            return self._analyze_messages(client, model_name, messages)
        except Exception as exc:
            if len(images) < 2 or not _is_multi_image_rejection(exc):
                raise
            single = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    *_image_content_parts(images[:1]),
                ],
            }]
            return self._analyze_messages(client, model_name, single)

    def analyze(self, base64_img: str | list[str], verbose: bool = False,
                prompt_override: str | None = None) -> dict[str, Any]:
        """Analyze one or more images using the OpenAI vision API.

        Args:
            base64_img: Base64-encoded JPEG image data, or a list of frames
                (video analysis) sent together in the same user message.
            verbose: If True, include raw response in error details.
            prompt_override: Optional custom prompt.

        Returns:
            Result dict with parsed data or error information.
        """
        result = {'ok': False, 'data': None, 'error': None, 'detail': None, 'raw_response': None}
        if not self._api_key:
            result['error'] = 'api_key_missing'
            result['detail'] = 'API key not configured.'
            return result
        try:
            prompt = prompt_override or ""
            client = self._make_client()
            model_name = self._model or "gpt-4o"
            return self._analyze_with_image_fallback(
                client, model_name, prompt, _normalize_images(base64_img)
            )
        except Exception as exc:
            message = str(exc)
            lowered = message.lower()
            if _is_timeout_error(exc):
                result['error'] = 'openai_api_error'
                result['detail'] = _timeout_detail(self._timeout)
            elif "image input is not supported" in lowered or "mmproj" in lowered:
                result['error'] = 'vision_not_supported'
                result['detail'] = VISION_UNSUPPORTED_DETAIL
            else:
                result['error'] = 'openai_api_error'
                result['detail'] = f'OpenAI API request failed: {message}'
            return result

    def _analyze_prompt_only(self, prompt: str, verbose: bool = False) -> dict[str, Any]:
        """Send a text-only prompt to an OpenAI-compatible endpoint (no images).

        Used for document/audio analysis through the local llama.cpp runtime,
        which exposes the same chat-completions surface.

        Args:
            prompt: Full prompt text to send.
            verbose: If True, include raw response in error details.

        Returns:
            Result dict with parsed data or error information.
        """
        result = {'ok': False, 'data': None, 'error': None, 'detail': None, 'raw_response': None}
        if not self._api_key:
            result['error'] = 'api_key_missing'
            result['detail'] = 'API key not configured.'
            return result
        try:
            client = self._make_client()
            # Resolve the text model against what the server actually has loaded:
            # llama-server identifies models by GGUF path, not Ollama names, so an
            # Ollama-style name (e.g. "qwen2.5:3b") must fall back to the loaded
            # GGUF. Only validate when the server actually answered (non-empty
            # listing); otherwise trust the configured name (offline / mocked).
            text_model = self.text_model or ""
            available = self.available_models()
            if text_model and available and text_model not in available:
                text_model = ""
            model_name = text_model or self._model or "gpt-4o"
            return self._analyze_messages(
                client,
                model_name,
                messages=[{
                    "role": "user",
                    "content": [{"type": "text", "text": prompt}],
                }],
            )
        except Exception as exc:
            result['error'] = 'openai_api_error'
            result['detail'] = _timeout_detail(self._timeout) if _is_timeout_error(exc) \
                else f'OpenAI API request failed: {exc}'
            return result

    def health_check(self) -> dict[str, Any]:
        """Check if an OpenAI API key is configured.

        Returns:
            Dict with 'ok' boolean and 'message' string.
        """
        return {"ok": bool(self._api_key), "message": "API key set" if self._api_key else "No API key configured"}

    def available_models(self) -> list[str]:
        """List models available for this provider.

        Returns:
            List of model name strings supplied at construction time.
        """
        return list(self._models)


LLAMACPP_DEFAULT_URL = "http://localhost:8080"


def _llamacpp_base_url(llamacpp_config: dict[str, Any] | None = None) -> str:
    """Return the OpenAI-compatible base URL for a local llama.cpp server.

    Args:
        llamacpp_config: The ``model.llamacpp`` mapping supplied by the facade.
            ``LLAMACPP_BASE_URL`` from the environment wins when set.

    Returns:
        Base URL ending in ``/v1``.
    """
    env_url = os.environ.get("LLAMACPP_BASE_URL", "").strip()
    if env_url:
        url = env_url.rstrip("/")
        if not url.endswith("/v1"):
            url = url + "/v1"
        return url
    cfg_url = str((llamacpp_config or {}).get("base_url", "") or "")
    if cfg_url:
        url = cfg_url.rstrip("/")
        if not url.endswith("/v1"):
            url = url + "/v1"
        return url
    return LLAMACPP_DEFAULT_URL + "/v1"


class LlamaCppProvider(OpenAIProvider):
    """Runtime provider for a local llama.cpp ``llama-server``.

    Uses the same OpenAI-compatible surface as ``OpenAIProvider`` pointed at
    the local server. A dummy API key satisfies the OpenAI client; llama-server
    does not authenticate. ``available_models()`` lists only the models the
    running server has loaded, mirroring llama.cpp's honest reporting.
    """

    def __init__(self, base_url: str | None = None, gguf_path: str | None = None,
                 text_model: str | None = None, vision: bool | None = None,
                 timeout: float | None = None) -> None:
        """Point an OpenAI-compatible client at the local llama-server.

        Args:
            base_url: Server base URL; the environment or configured default when omitted.
            gguf_path: Loaded GGUF path used as the model id; the server's own
                listing when omitted.
            text_model: Text model id; the configured default when omitted.
            vision: Whether the loaded model has a projector. ``False`` makes
                image analysis fail fast with an actionable message instead of
                a raw server 500; ``None`` leaves the server to decide.
            timeout: Per-request timeout in seconds; the facade passes the
                configured value, the default applies when omitted.
        """
        super().__init__(
            base_url=base_url if base_url is not None else _llamacpp_base_url(),
            text_model=text_model,
            timeout=timeout,
        )
        self._api_key = "local"
        self._vision = vision
        # llama-server identifies the loaded model by its GGUF path (not the
        # Ollama-style name stored in the model settings), so resolve the
        # model id from the supplied gguf_path or the server's own listing.
        if gguf_path:
            self._model = gguf_path
        else:
            try:
                models = self.available_models()
                self._model = models[0] if models else ""
            except Exception:
                self._model = ""

    def analyze(self, base64_img: str | list[str], verbose: bool = False,
                prompt_override: str | None = None) -> dict[str, Any]:
        """Analyze an image, refusing clearly when the model has no projector.

        llama-server answers a raw 500 ("image input is not supported") for a
        text-only model; catching it here gives the user an actionable message
        instantly instead of a server error string.
        """
        if self._vision is False:
            return {
                'ok': False, 'data': None, 'error': 'vision_not_supported',
                'detail': VISION_UNSUPPORTED_DETAIL, 'raw_response': None,
            }
        return super().analyze(base64_img, verbose=verbose, prompt_override=prompt_override)

    def available_models(self) -> list[str]:
        """List models advertised by the running llama-server.

        Returns:
            List of model name strings, or [] if the server is unreachable.
        """
        try:
            client = self._make_client()
            resp = client.models.list()
            return [m.id for m in getattr(resp, "data", [])]
        except Exception:
            return []


# -----------------------------------------------------------------------------
# REGISTRY
# -----------------------------------------------------------------------------

PROVIDER_REGISTRY: dict[str, type[AIProvider]] = {}


def register_provider(name: str, cls: type[AIProvider]) -> None:
    """Register a provider class in the provider registry.

    Args:
        name: Short identifier for the provider (e.g. 'llamacpp').
        cls: Provider class that subclasses AIProvider.
    """
    PROVIDER_REGISTRY[name] = cls


def get_provider(
    name: str,
    *,
    provider_configs: dict[str, dict[str, Any]] | None = None,
    text_model: str | None = None,
    llamacpp_base_url: str | None = None,
    llamacpp_gguf_path: str | None = None,
    llamacpp_vision: bool | None = None,
    request_timeout_s: float | None = None,
    secret_registrar: Callable[[str], None] | None = None,
) -> AIProvider:
    """Instantiate and configure a registered provider by name.

    Args:
        name: Provider identifier registered via register_provider.
        provider_configs: Per-provider settings mapping (models, selected model).
        text_model: Text model id handed to the provider.
        llamacpp_base_url: Base URL for the llama.cpp provider.
        llamacpp_gguf_path: Loaded GGUF path for the llama.cpp provider.
        llamacpp_vision: Whether the loaded llama.cpp model can read images
            (a projector is configured). ``None`` leaves it unknown.
        request_timeout_s: Per-request timeout in seconds (the facade reads
            ``model.llamacpp.request_timeout_s``); the provider default applies
            when omitted.
        secret_registrar: Callback registering API keys for redaction.

    Returns:
        Configured AIProvider instance with API key and model set.

    Raises:
        ValueError: If name is not in the provider registry.
    """
    cls = PROVIDER_REGISTRY.get(name)
    if not cls:
        raise ValueError(f"Unknown provider: {name}")
    kwargs: dict[str, Any] = {}
    if text_model is not None:
        kwargs["text_model"] = text_model
    if issubclass(cls, OpenAIProvider):
        kwargs["timeout"] = request_timeout_s
    if issubclass(cls, LlamaCppProvider):
        if llamacpp_base_url is not None:
            kwargs["base_url"] = llamacpp_base_url
        if llamacpp_gguf_path is not None:
            kwargs["gguf_path"] = llamacpp_gguf_path
        kwargs["vision"] = llamacpp_vision
    inst = cls(**kwargs)
    inst._secret_registrar = secret_registrar
    pconf = (provider_configs or {}).get(name, {})
    valid_models = pconf.get("models", [])
    saved_model = pconf.get("selected_model", "")
    if saved_model and (saved_model in valid_models or not valid_models):
        inst.model = saved_model
    elif valid_models:
        inst.model = valid_models[0]
    if isinstance(inst, OpenAIProvider):
        inst._models = list(valid_models)
    return inst


def list_providers() -> list[str]:
    """Return all registered provider names."""
    return list(PROVIDER_REGISTRY.keys())


register_provider("llamacpp", LlamaCppProvider)


# -----------------------------------------------------------------------------
# ANALYSIS ENTRY POINTS
# -----------------------------------------------------------------------------


def analyze_asset_with_ai(
    base64_img: str | list[str],
    verbose: bool = False,
    retry: bool = True,
    audio_transcription: str | None = None,
    *,
    current_provider: str = "llamacpp",
    model_name: str = "",
    active_prompt: str = "",
    provider_factory: Callable[[str], AIProvider] | None = None,
    fallback_provider: str = "llamacpp",
) -> dict[str, Any]:
    """Analyze an image (or several frames) using the active AI provider.

    Args:
        base64_img: Base64-encoded JPEG image data, or a list of frames sent
            together in one message.
        verbose: If True, include raw response in error details.
        retry: Unused, kept for API compatibility.
        audio_transcription: Optional audio transcription text to include in the prompt.
        current_provider: Provider id to use (the facade passes the active one).
        model_name: Vision model id to assign to the provider.
        active_prompt: Prompt template supplied by the caller.
        provider_factory: Provider lookup callable (the facade passes its
            monkeypatchable ``get_provider``); defaults to this module's.
        fallback_provider: Provider used when ``current_provider`` is unknown.

    Returns:
        Result dict with parsed data or error information.
    """
    factory = provider_factory or get_provider
    try:
        provider = factory(current_provider)
    except ValueError:
        provider = factory(fallback_provider)
    provider.model = model_name
    prompt_override = active_prompt
    if audio_transcription:
        prompt_override = (
            f"Audio transcription (if available):\n{audio_transcription}\n\n---\n\n"
            f"{active_prompt}"
        )
    return provider.analyze(base64_img, verbose=verbose, prompt_override=prompt_override)


def analyze_document_with_ai(
    text_content: str,
    verbose: bool = False,
    *,
    current_provider: str = "llamacpp",
    model_name: str = "",
    text_model: str | None = None,
    active_prompt: str = "",
    provider_factory: Callable[[str], AIProvider] | None = None,
    fallback_provider: str = "llamacpp",
) -> dict[str, Any]:
    """Analyze document text using the active AI provider.

    Args:
        text_content: Extracted text from the document.
        verbose: If True, include raw response in error details.
        current_provider: Provider id to use (the facade passes the active one).
        model_name: Vision model id to assign to the provider.
        text_model: Text model id to assign; the configured default when omitted.
        active_prompt: Prompt template supplied by the caller.
        provider_factory: Provider lookup callable (the facade passes its
            monkeypatchable ``get_provider``); defaults to this module's.
        fallback_provider: Provider used when ``current_provider`` is unknown.

    Returns:
        Result dict with parsed data or error information.
    """
    factory = provider_factory or get_provider
    try:
        provider = factory(current_provider)
    except ValueError:
        provider = factory(fallback_provider)
    provider.model = model_name
    provider.text_model = DEFAULT_TEXT_MODEL if text_model is None else text_model
    provider.active_prompt = active_prompt
    return provider.analyze_text(text_content, verbose=verbose)


def _format_ai_error(
    ai_result: dict[str, Any],
    verbose: bool = False,
    *,
    redact: Callable[[str | None], str] | None = None,
) -> str:
    """Format an AI result error into a human-readable message string.

    Args:
        ai_result: Result dict from an AI provider analyze() call.
        verbose: If True, append a snippet of the raw model response.
        redact: Optional redaction callable (the facade supplies its secret
            redaction so registered keys stay masked).

    Returns:
        Formatted error message string.
    """
    error_type = ai_result.get('error', 'unknown')
    detail = ai_result.get('detail', 'Unknown error')
    messages = {
        'json_parse_error': f'AI response was not valid JSON -- {detail}',
        'missing_keys': detail,
        'empty_response': detail,
        'api_key_missing': detail,
        'openai_api_error': detail,
        'vision_not_supported': detail,
    }
    msg = messages.get(error_type, detail)
    if redact is not None:
        msg = redact(msg)
    if verbose and ai_result.get('raw_response'):
        snippet = ai_result['raw_response'][:500]
        if redact is not None:
            snippet = redact(snippet)
        msg += f"\n    [verbose] Raw model response: {snippet!r}"
    return msg

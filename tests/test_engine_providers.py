"""engine_providers is a self-contained leaf: values arrive as parameters.

These tests import the leaf directly (no ``engine`` facade) and prove the
provider layer works without reading any facade globals.
"""

from __future__ import annotations

from typing import Any

from engine_providers import (
    AIProvider,
    LlamaCppProvider,
    _format_ai_error,
    _llamacpp_base_url,
    get_provider,
    list_providers,
    register_provider,
    set_default_text_model,
)


class _StubProvider(AIProvider):
    def analyze(self, base64_img: str, verbose: bool = False,
                prompt_override: str | None = None) -> dict[str, Any]:
        return {"ok": True}

    def health_check(self) -> dict[str, Any]:
        return {"ok": True}

    def available_models(self) -> list[str]:
        return ["stub"]


class TestLlamacppBaseUrl:
    def test_uses_explicit_config(self, monkeypatch):
        monkeypatch.delenv("LLAMACPP_BASE_URL", raising=False)
        assert _llamacpp_base_url({"base_url": "http://example.test:9999"}) == \
            "http://example.test:9999/v1"

    def test_appends_v1_once(self, monkeypatch):
        monkeypatch.delenv("LLAMACPP_BASE_URL", raising=False)
        assert _llamacpp_base_url({"base_url": "http://example.test:9999/v1/"}) == \
            "http://example.test:9999/v1"

    def test_environment_wins(self, monkeypatch):
        monkeypatch.setenv("LLAMACPP_BASE_URL", "http://env.test:1234")
        assert _llamacpp_base_url({"base_url": "http://example.test:9999"}) == \
            "http://env.test:1234/v1"


class TestRegistry:
    def test_get_provider_uses_explicit_settings(self):
        register_provider("stub_settings", _StubProvider)
        assert "stub_settings" in list_providers()
        prov = get_provider(
            "stub_settings",
            provider_configs={"stub_settings": {"models": ["a", "b"], "selected_model": "b"}},
            text_model="explicit-text",
        )
        assert isinstance(prov, _StubProvider)
        assert prov.model == "b"
        assert prov.text_model == "explicit-text"

    def test_selected_model_falls_back_to_first(self):
        register_provider("stub_first", _StubProvider)
        prov = get_provider(
            "stub_first",
            provider_configs={"stub_first": {"models": ["first", "second"]}},
        )
        assert prov.model == "first"

    def test_unknown_provider(self):
        import pytest

        with pytest.raises(ValueError, match="Unknown provider"):
            get_provider("definitely_not_registered")


class TestDefaults:
    def test_llamacpp_provider_is_self_contained(self):
        # gguf_path avoids a network probe of the local server.
        prov = LlamaCppProvider(base_url="http://127.0.0.1:8080/v1", gguf_path="model.gguf")
        assert prov._base_url.endswith("/v1")
        assert prov._api_key == "local"
        assert prov.model == "model.gguf"

    def test_facade_sets_text_model_default(self):
        previous = set_default_text_model("facade-text")
        try:
            assert _StubProvider().text_model == "facade-text"
        finally:
            set_default_text_model(previous)


class TestFormatAiError:
    def test_redaction_is_supplied_by_the_caller(self):
        msg = _format_ai_error(
            {"error": "openai_api_error", "detail": "key sk-123 failed"},
            redact=lambda text: (text or "").replace("sk-123", "[REDACTED]"),
        )
        assert "sk-123" not in msg
        assert "[REDACTED]" in msg

    def test_without_redaction_keeps_detail(self):
        msg = _format_ai_error({"error": "unknown", "detail": "plain detail"})
        assert "plain detail" in msg

from unittest.mock import MagicMock, patch

import openai
import pytest

import engine
from engine import (
    TEXT_MODEL_NAME,
    AIProvider,
    LlamaCppProvider,
    OpenAIProvider,
    _llamacpp_server_running,
    get_provider,
    list_providers,
    register_provider,
)

# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class TestProviderRegistry:
    def test_list_includes_llamacpp(self):
        names = list_providers()
        assert "llamacpp" in names

    def test_get_llamacpp(self):
        prov = get_provider("llamacpp")
        assert isinstance(prov, LlamaCppProvider)
        assert prov._base_url.endswith("/v1")

    def test_get_unknown_provider(self):
        with pytest.raises(ValueError, match="Unknown provider"):
            get_provider("nonexistent")

    def test_register_custom(self):
        class FakeProvider(AIProvider):
            def analyze(self, img, **kw): return {"ok": True}
            def health_check(self): return {"ok": True}
            def available_models(self): return ["fake"]
        register_provider("fake_test", FakeProvider)
        names = list_providers()
        assert "fake_test" in names
        prov = get_provider("fake_test")
        assert isinstance(prov, FakeProvider)


# ---------------------------------------------------------------------------
# Helper: _parse_and_validate
# ---------------------------------------------------------------------------

class TestParseAndValidate:
    def test_valid_json(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        raw = '{"new_filename": "test_file", "topic": "test"}'
        result = prov._parse_and_validate(raw)
        assert result["ok"] is True
        assert result["data"]["new_filename"] == "test_file"

    def test_invalid_json(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        result = prov._parse_and_validate("not json")
        assert result["ok"] is False
        assert result["error"] == "json_parse_error"

    def test_missing_new_filename(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        result = prov._parse_and_validate('{"topic": "test"}')
        assert result["ok"] is False
        assert result["error"] == "missing_keys"

    def test_empty_string(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        result = prov._parse_and_validate("")
        assert result["ok"] is False
        assert result["error"] == "empty_response"

    def test_json_with_code_block(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        raw = '```json\n{"new_filename": "test", "topic": "x"}\n```'
        result = prov._parse_and_validate(raw)
        assert result["ok"] is True

    def test_json_with_plain_block(self):
        prov = LlamaCppProvider(gguf_path="model.gguf")
        raw = '```\n{"new_filename": "test", "topic": "x"}\n```'
        result = prov._parse_and_validate(raw)
        assert result["ok"] is True


# ---------------------------------------------------------------------------
# LlamaCppProvider (local llama.cpp llama-server runtime)
# ---------------------------------------------------------------------------

class TestLlamaCppProvider:
    def setup_method(self):
        self.prov = LlamaCppProvider(gguf_path="model.gguf")

    def test_inherits_from_openai(self):
        assert isinstance(self.prov, OpenAIProvider)

    def test_base_url_points_at_local_server(self):
        assert self.prov._base_url.startswith("http")
        assert self.prov._base_url.endswith("/v1")

    def test_dummy_api_key_set(self):
        # llama-server does not authenticate; a placeholder satisfies the client.
        assert self.prov._api_key == "local"

    def test_model_property(self):
        self.prov.model = "test-model"
        assert self.prov.model == "test-model"

    def test_text_model_default(self):
        assert self.prov.text_model == TEXT_MODEL_NAME

    @patch("engine.openai.OpenAI")
    def test_analyze_success(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "sunset_beach", "topic": "beach", "description": "sunset", '
            '"tags": ["sunset", "beach"], "overall_visual_summary": "A beautiful sunset at the beach.", '
            '"suggested_category": "landscapes_broll"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is True
        assert result["data"]["new_filename"] == "sunset_beach"

    @patch("engine.openai.OpenAI")
    def test_analyze_api_error(self, mock_openai):
        mock_openai.side_effect = Exception("Connection refused")
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is False
        assert result["error"] == "openai_api_error"

    @patch("engine.openai.OpenAI")
    def test_analyze_text_uses_text_model(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "report_summary", "topic": "report", "description": "summary", '
            '"tags": ["report"], "overall_visual_summary": "Report summary", '
            '"suggested_category": "documents_broll"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        self.prov.text_model = "qwen2.5:3b"
        result = self.prov.analyze_text("Some document text")
        assert result["ok"] is True
        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == "qwen2.5:3b"
        content = kwargs["messages"]
        assert not any(isinstance(p, dict) and p.get("type") == "image_url" for p in content)

    @patch("engine.openai.OpenAI")
    def test_analyze_text_falls_back_to_vision_model(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "report_summary", "topic": "report", "description": "summary", '
            '"tags": ["report"], "overall_visual_summary": "Report summary", '
            '"suggested_category": "documents_broll"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        self.prov.model = "vision-model"
        self.prov.text_model = ""
        result = self.prov.analyze_text("Some document text")
        assert result["ok"] is True
        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == self.prov._model

    @patch("engine.openai.OpenAI")
    def test_analyze_sends_vision_model_for_images(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "sunset_beach", "topic": "beach", "description": "sunset", '
            '"tags": ["sunset", "beach"], "overall_visual_summary": "A beautiful sunset.", '
            '"suggested_category": "landscapes_broll"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        self.prov.model = "vision-model"
        self.prov.text_model = "qwen2.5:3b"
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is True
        kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == self.prov._model
        parts = kwargs["messages"][0]["content"]
        assert any(isinstance(p, dict) and p.get("type") == "image_url" for p in parts)

    def test_analyze_document_with_ai_uses_config_text_model(self, monkeypatch):
        import engine as engine_mod

        calls = {}

        class FakeProv:
            def __init__(self):
                self.model = ""
                self.text_model = ""

            def analyze_text(self, text, verbose=False):
                calls["model"] = self.model
                calls["text_model"] = self.text_model
                return {"ok": True, "data": {"new_filename": "x"}}

        monkeypatch.setattr(engine_mod, "get_provider", lambda name: FakeProv())
        monkeypatch.setitem(engine_mod.config, "model", {
            "name": "vision-model", "text_model": "tiny-text",
            "temperature": 0.15, "num_ctx": 8192,
        })
        engine_mod.analyze_document_with_ai("doc text")
        assert calls["model"] == "vision-model"
        assert calls["text_model"] == "tiny-text"

    @patch("engine.openai.OpenAI")
    def test_available_models_down_returns_empty(self, mock_openai):
        mock_openai.side_effect = Exception("connection refused")
        assert self.prov.available_models() == []

    @patch("engine.openai.OpenAI")
    def test_available_models_lists_loaded_models(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        m1 = MagicMock()
        m1.id = "qwen3-vl:14b"
        m2 = MagicMock()
        m2.id = "llama-3.2:3b"
        resp = MagicMock()
        resp.data = [m1, m2]
        mock_client.models.list.return_value = resp
        models = self.prov.available_models()
        assert "qwen3-vl:14b" in models
        assert "llama-3.2:3b" in models

    def test_api_key_property(self):
        self.prov.api_key = "test-key"
        assert self.prov.api_key == "test-key"


# ---------------------------------------------------------------------------
# OpenAIProvider (base class for the local OpenAI-compatible llama.cpp adapter)
# ---------------------------------------------------------------------------

class TestOpenAIProvider:
    def setup_method(self):
        self.prov = OpenAIProvider()
        self.prov.api_key = "fake-openai-key"
        self.prov.model = "gpt-4o"

    @patch("engine.openai.OpenAI")
    def test_analyze_success(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "sunset_paris", "topic": "paris", "description": "sunset", '
            '"tags": ["sunset", "paris"], "overall_visual_summary": "Sunset in Paris.", '
            '"suggested_category": "landscapes_broll"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is True
        assert result["data"]["new_filename"] == "sunset_paris"

    def test_analyze_no_api_key(self):
        self.prov.api_key = ""
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is False
        assert result["error"] == "api_key_missing"

    @patch("engine.openai.OpenAI")
    def test_analyze_api_error(self, mock_openai):
        mock_openai.side_effect = Exception("401 Invalid API key")
        result = self.prov.analyze("fake_base64")
        assert result["ok"] is False
        assert result["error"] == "openai_api_error"

    def test_health_check_with_key(self):
        result = self.prov.health_check()
        assert result["ok"] is True

    def test_health_check_no_key(self):
        self.prov.api_key = ""
        result = self.prov.health_check()
        assert result["ok"] is False

    def test_available_models(self):
        from engine import config
        models = self.prov.available_models()
        assert "gpt-4o" in models or not config.get("model", {}).get("providers", {}).get("openai", {}).get("models")


# ---------------------------------------------------------------------------
# Structured-output compatibility fallback (local llama-server builds)
# ---------------------------------------------------------------------------

class TestOpenAICompatStructuredFallback:
    """Strict ``json_schema`` response_format may 400 on local llama-server builds.

    ``_request_completion`` must fall back to a plain completion on a 400
    (OpenAI SDK ``BadRequestError``) so analysis still works against older
    llama.cpp binaries; anything else propagates.
    """

    @patch("engine.openai.OpenAI")
    def test_falls_back_on_400_badrequest(self, mock_openai):
        mock_client = mock_openai.return_value
        err = openai.BadRequestError(
            message='Either "json_schema" or "grammar" can be specified',
            response=MagicMock(status_code=400),
            body=None,
        )
        mock_client.chat.completions.create.side_effect = [err, MagicMock()]
        prov = OpenAIProvider(base_url="http://127.0.0.1:8080/v1")
        prov._api_key = "local"
        prov._request_completion(mock_client, "qwen3-vl:14b", [{"role": "user", "content": "hi"}])

        assert mock_client.chat.completions.create.call_count == 2
        first_kwargs = mock_client.chat.completions.create.call_args_list[0].kwargs
        second_kwargs = mock_client.chat.completions.create.call_args_list[1].kwargs
        assert first_kwargs["response_format"]["type"] == "json_schema"
        assert "response_format" not in second_kwargs

    @patch("engine.openai.OpenAI")
    def test_rejects_other_badrequests(self, mock_openai):
        mock_client = mock_openai.return_value
        from openai import BadRequestError
        err = BadRequestError(
            message="model not found",
            response=MagicMock(status_code=404),
            body=None,
        )
        mock_client.chat.completions.create.side_effect = err
        prov = OpenAIProvider(base_url="http://127.0.0.1:8080/v1")
        prov._api_key = "local"
        with pytest.raises(BadRequestError):
            prov._request_completion(mock_client, "qwen3-vl:14b", [{"role": "user", "content": "hi"}])
        assert mock_client.chat.completions.create.call_count == 1


class TestLlamaCppDetection:
    @patch("engine.requests.get")
    def test_server_running(self, mock_get):
        mock_get.return_value.status_code = 200
        assert _llamacpp_server_running() is True

    @patch("engine.requests.get")
    def test_server_down(self, mock_get):
        mock_get.side_effect = ConnectionError("refused")
        assert _llamacpp_server_running() is False

    @patch("engine.requests.get")
    def test_non_200(self, mock_get):
        mock_get.return_value.status_code = 503
        assert _llamacpp_server_running() is False


# ---------------------------------------------------------------------------
# Provider routing (switch_ai_provider)
# ---------------------------------------------------------------------------

class TestProviderRouting:
    @patch("engine.switch_ai_provider")
    def test_switch_returns_result(self, mock_switch):
        mock_switch.return_value = {"ok": True, "message": "Switched to local llama.cpp."}
        from engine import switch_ai_provider as real_switch
        with patch("engine.check_environment") as mock_env:
            mock_env.return_value = {"llamacpp_running": True, "model_available": True, "errors": []}
            with patch("engine.save_config"):
                result = real_switch("llamacpp")
                assert result["ok"] is True


# ---------------------------------------------------------------------------
# _format_ai_error (error types)
# ---------------------------------------------------------------------------

class TestFormatAiError:
    def test_openai_api_error(self):
        from engine import _format_ai_error
        msg = _format_ai_error({"error": "openai_api_error", "detail": "401 Unauthorized"})
        assert "401" in msg or "openai" in msg.lower()

    def test_api_key_missing(self):
        from engine import _format_ai_error
        msg = _format_ai_error({"error": "api_key_missing", "detail": "No API key"})
        assert "No API key" in msg or "api_key" in msg.lower()

    def test_unknown_error(self):
        from engine import _format_ai_error
        msg = _format_ai_error({"error": "unknown", "detail": "Something broke"})
        assert "Something broke" in msg

    def test_verbose_includes_raw(self):
        from engine import _format_ai_error
        msg = _format_ai_error(
            {"error": "openai_api_error", "detail": "fail", "raw_response": "RAW DATA"},
            verbose=True,
        )
        assert "RAW DATA" in msg


# ---------------------------------------------------------------------------
# One-shot repair of malformed JSON answers
# ---------------------------------------------------------------------------

def _completion(content: str, finish_reason: str = "stop", reasoning: str = ""):
    message = MagicMock()
    message.content = content
    message.reasoning_content = reasoning
    choice = MagicMock()
    choice.message = message
    choice.finish_reason = finish_reason
    response = MagicMock()
    response.choices = [choice]
    return response


def _provider_with_client(monkeypatch, client, timeout=None):
    prov = LlamaCppProvider(
        base_url="http://127.0.0.1:8080/v1", gguf_path="model.gguf", timeout=timeout
    )
    monkeypatch.setattr(prov, "_make_client", lambda: client)
    return prov


class TestMalformedJsonRepair:
    def test_invalid_then_valid_repairs_once(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            _completion("this is not json"),
            _completion('{"new_filename": "fixed_name"}'),
        ]
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze("fake_base64")

        assert result["ok"] is True
        assert result["data"]["new_filename"] == "fixed_name"
        assert client.chat.completions.create.call_count == 2
        repair_messages = client.chat.completions.create.call_args_list[1].kwargs["messages"]
        assert repair_messages[-2] == {"role": "assistant", "content": "this is not json"}
        assert repair_messages[-1]["role"] == "user"
        assert "JSON decode failed" in repair_messages[-1]["content"]
        assert "ONLY the JSON object" in repair_messages[-1]["content"]
        # The repair names the schema keys the model must return.
        from engine_providers import AssetAnalysisResponse
        for key in AssetAnalysisResponse.model_fields:
            assert key in repair_messages[-1]["content"], key
        # The original user message (with the image) is reused, not rebuilt.
        image_parts = [
            part for message in repair_messages if isinstance(message["content"], list)
            for part in message["content"]
            if isinstance(part, dict) and part.get("type") == "image_url"
        ]
        assert len(image_parts) == 1

    def test_invalid_twice_returns_second_error(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            _completion("not json"),
            _completion('{"topic": "no filename"}'),
        ]
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze("fake_base64")

        assert result["ok"] is False
        assert result["error"] == "missing_keys"
        assert result["raw_response"] == '{"topic": "no filename"}'
        assert client.chat.completions.create.call_count == 2

    def test_api_error_is_not_repaired(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = Exception("connection reset")
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze("fake_base64")

        assert result["ok"] is False
        assert result["error"] == "openai_api_error"
        assert client.chat.completions.create.call_count == 1

    def test_empty_reply_is_not_repaired(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = [_completion("")]
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze("fake_base64")

        assert result["ok"] is False
        assert result["error"] == "openai_api_error"
        assert client.chat.completions.create.call_count == 1


# ---------------------------------------------------------------------------
# Explicit, configurable request timeout
# ---------------------------------------------------------------------------

class TestRequestTimeout:
    def test_configured_timeout_reaches_the_provider(self, monkeypatch):
        monkeypatch.setattr(engine, "config", {
            "model": {"llamacpp": {"request_timeout_s": 42}},
        })
        captured = {}
        monkeypatch.setattr(
            engine._engine_providers,
            "get_provider",
            lambda name, **kwargs: captured.update(kwargs),
        )

        engine.get_provider("llamacpp")

        assert captured["request_timeout_s"] == 42

    def test_configured_timeout_is_used(self):
        with patch("engine.openai.OpenAI") as mock_openai:
            OpenAIProvider(timeout=42)._make_client()
        assert mock_openai.call_args.kwargs["timeout"] == 42

    def test_default_timeout_when_key_is_absent(self):
        with patch("engine.openai.OpenAI") as mock_openai:
            OpenAIProvider()._make_client()
        assert mock_openai.call_args.kwargs["timeout"] == 900

    def test_timeout_error_is_readable(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = TimeoutError("Request timed out")
        prov = _provider_with_client(monkeypatch, client, timeout=42)

        result = prov.analyze("fake_base64")

        assert result["ok"] is False
        assert result["error"] == "openai_api_error"
        assert "timed out" in result["detail"].lower()
        assert "42" in result["detail"]
        assert client.chat.completions.create.call_count == 1

    def test_sdk_timeout_error_is_readable(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = openai.APITimeoutError(
            request=MagicMock())
        prov = _provider_with_client(monkeypatch, client, timeout=30)

        result = prov.analyze("fake_base64")

        assert result["error"] == "openai_api_error"
        assert "30" in result["detail"]


# ---------------------------------------------------------------------------
# Multiple video frames in one message
# ---------------------------------------------------------------------------

class _BadImageRequestError(Exception):
    """Stand-in for a 400/422 about the content or image parts."""

    status_code = 400


def _image_parts(call) -> list[dict]:
    content = call.kwargs["messages"][0]["content"]
    return [part for part in content if part.get("type") == "image_url"]


class TestMultiImageAnalysis:
    def test_two_frames_become_two_image_parts(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.return_value = _completion('{"new_filename": "x"}')
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze(["frame-a", "frame-b"], prompt_override="describe")

        assert result["ok"] is True
        parts = _image_parts(client.chat.completions.create.call_args)
        assert [p["image_url"]["url"] for p in parts] == [
            "data:image/jpeg;base64,frame-a",
            "data:image/jpeg;base64,frame-b",
        ]

    def test_one_frame_list_builds_one_image_part(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.return_value = _completion('{"new_filename": "x"}')
        prov = _provider_with_client(monkeypatch, client)

        prov.analyze(["frame-a"], prompt_override="describe")

        assert len(_image_parts(client.chat.completions.create.call_args)) == 1

    def test_plain_string_still_builds_one_image_part(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.return_value = _completion('{"new_filename": "x"}')
        prov = _provider_with_client(monkeypatch, client)

        prov.analyze("frame-a", prompt_override="describe")

        assert len(_image_parts(client.chat.completions.create.call_args)) == 1

    def test_rejected_multi_image_falls_back_to_the_first_frame(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            _BadImageRequestError("invalid content: expected a single image part"),
            _completion('{"new_filename": "x"}'),
        ]
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze(["frame-a", "frame-b"], prompt_override="describe")

        assert result["ok"] is True
        assert client.chat.completions.create.call_count == 2
        parts = _image_parts(client.chat.completions.create.call_args_list[1])
        assert len(parts) == 1
        assert parts[0]["image_url"]["url"].endswith("frame-a")

    def test_vision_refusal_is_not_retried_with_one_frame(self, monkeypatch):
        client = MagicMock()
        client.chat.completions.create.side_effect = _BadImageRequestError(
            "image input is not supported without the mmproj projector"
        )
        prov = _provider_with_client(monkeypatch, client)

        result = prov.analyze(["frame-a", "frame-b"], prompt_override="describe")

        assert result["ok"] is False
        assert result["error"] == "vision_not_supported"
        assert client.chat.completions.create.call_count == 1

    def test_text_only_model_refuses_before_any_request(self, monkeypatch):
        client = MagicMock()
        prov = _provider_with_client(monkeypatch, client)
        prov._vision = False

        result = prov.analyze(["frame-a", "frame-b"], prompt_override="describe")

        assert result["error"] == "vision_not_supported"
        assert client.chat.completions.create.call_count == 0


"""Tests for the llama.cpp default-runtime setup path: GGUF catalog,
recommendations, runtime URL resolution, config wiring, server lifecycle, and
the OpenAI-compatible text/vision surface used by LlamaCppProvider."""

import copy
import re
from unittest.mock import MagicMock, patch

import pytest

import engine

# ---------------------------------------------------------------------------
# GGUF catalog + recommendations
# ---------------------------------------------------------------------------

class TestLlamaCppGguCatalog:
    def test_vision_and_text_kinds(self):
        kinds = {m["kind"] for m in engine.LLAMACPP_GGUF_CATALOG}
        assert kinds == {"vision", "text"}

    def test_entries_have_fields(self):
        for m in engine.LLAMACPP_GGUF_CATALOG:
            assert m["name"] and ":" in m["name"]
            assert m["label"] and m["size"] and m["desc"]
            assert m["url"].startswith("https://")
            assert re.fullmatch(r"[0-9a-f]{64}", m["sha256"])
            if m["kind"] == "vision":
                assert m["mmproj_url"].startswith("https://")
                assert re.fullmatch(r"[0-9a-f]{64}", m["mmproj_sha256"])

    def test_vision_aliases_are_vision(self):
        for m in engine.LLAMACPP_GGUF_CATALOG:
            if m["kind"] == "vision":
                assert engine._is_vision_model(m["name"])

    def test_text_aliases_are_not_vision(self):
        for m in engine.LLAMACPP_GGUF_CATALOG:
            if m["kind"] == "text":
                assert not engine._is_vision_model(m["name"])

    def test_gguf_paths_map(self):
        gguf, mmproj = engine._llamacpp_gguf_paths("qwen2.5vl:7b")
        assert gguf.name == "qwen2-vl-7b-q4_k_m.gguf"
        assert mmproj.name == "mmproj-qwen2-vl-7b-q8_0.gguf"
        gguf2, mmproj2 = engine._llamacpp_gguf_paths("qwen2.5:3b")
        assert gguf2.name == "qwen2.5-3b-instruct-q4_k_m.gguf"
        assert mmproj2 == engine.Path("")


class TestRecommendedLlamaCppModels:
    def test_documents_only_recommends_text(self, monkeypatch):
        monkeypatch.setattr(engine, "_has_gpu", lambda: False)
        rec = engine.recommended_llamacpp_models(["documents"])
        assert "vision" not in rec
        assert rec["text"] == "qwen2.5:3b"

    def test_gpu_vision_is_7b(self, monkeypatch):
        monkeypatch.setattr(engine, "_has_gpu", lambda: True)
        rec = engine.recommended_llamacpp_models(["videos"])
        assert rec["vision"] == "qwen2.5vl:7b"

    def test_cpu_vision_is_2b(self, monkeypatch):
        monkeypatch.setattr(engine, "_has_gpu", lambda: False)
        rec = engine.recommended_llamacpp_models(["videos"])
        assert rec["vision"] == "qwen2.5vl:2b"


# ---------------------------------------------------------------------------
# Runtime download URL resolution
# ---------------------------------------------------------------------------

class _FakeReleases:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class TestLlamaRuntimeUrls:
    def test_offline_uses_pinned_fallbacks(self, monkeypatch):
        def boom(url, timeout=10):
            raise OSError("offline")
        monkeypatch.setattr(engine.requests, "get", boom)
        urls = engine._llamacpp_runtime_urls()
        assert urls
        assert all(u.startswith("https://github.com/ggml-org/llama.cpp/releases/download/")
                   for u in urls)
        assert any("-win-cpu-x64" in u for u in urls)

    def test_latest_prefers_win_cpu_zip(self, monkeypatch):
        def fake_get(url, timeout=10):
            return _FakeReleases({"tag_name": "b10327", "assets": [
                {"name": "llama-b10327-bin-win-cpu-x64.zip",
                 "browser_download_url": "https://github.com/x/win-cpu.zip"},
                {"name": "llama-b10327-bin-win-cuda-12.4-x64.zip",
                 "browser_download_url": "https://github.com/x/cuda.zip"},
            ]})
        monkeypatch.setattr(engine.requests, "get", fake_get)
        urls = engine._llamacpp_runtime_urls()
        assert urls[0] == "https://github.com/x/win-cpu.zip"
        assert any("cpu" in u for u in urls)


class TestLlamaRuntimeDigests:
    def test_offline_includes_pinned_digests(self, monkeypatch):
        def boom(url, timeout=10):
            raise OSError("offline")
        monkeypatch.setattr(engine.requests, "get", boom)
        digests = engine._llamacpp_runtime_digests()
        assert digests
        for url, digest in digests.items():
            assert url.startswith("https://")
            assert re.fullmatch(r"[0-9a-f]{64}", digest)

    def test_pinned_digests_match_pinned_urls(self):
        digests = engine._llamacpp_runtime_digests()
        for url in engine.LLAMACPP_RUNTIME_PINNED:
            assert re.fullmatch(r"[0-9a-f]{64}", digests[url])

    def test_latest_digest_read_from_api(self, monkeypatch):
        def fake_get(url, timeout=10):
            return _FakeReleases({"tag_name": "b10360", "assets": [
                {"name": "llama-b10360-bin-win-cpu-x64.zip",
                 "browser_download_url": "https://github.com/x/latest.zip",
                 "digest": "sha256:62eed0fd4fbe7638f7db684259babcfc1e5a2892cbd5c9ebe149d196e3ff5ed5"},
                {"name": "llama-b10360-bin-win-cuda.zip",
                 "browser_download_url": "https://github.com/x/cuda.zip",
                 "digest": "sha256:1111111111111111111111111111111111111111111111111111111111111111"},
            ]})
        monkeypatch.setattr(engine.requests, "get", fake_get)
        digests = engine._llamacpp_runtime_digests()
        assert digests["https://github.com/x/latest.zip"] == (
            "62eed0fd4fbe7638f7db684259babcfc1e5a2892cbd5c9ebe149d196e3ff5ed5")

    def test_api_missing_digest_skips_url(self, monkeypatch):
        def fake_get(url, timeout=10):
            return _FakeReleases({"tag_name": "b10360", "assets": [
                {"name": "llama-b10360-bin-win-cpu-x64.zip",
                 "browser_download_url": "https://github.com/x/latest.zip"},
            ]})
        monkeypatch.setattr(engine.requests, "get", fake_get)
        digests = engine._llamacpp_runtime_digests()
        assert "https://github.com/x/latest.zip" not in digests
        assert digests  # pinned digests still present


class TestSha256Verify:
    def test_sha256_file_matches_expected(self, tmp_path):
        path = tmp_path / "data.bin"
        path.write_bytes(b"hello world")
        assert engine.sha256_file(path) == (
            "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9")

    def test_verify_sha256_ok(self, tmp_path):
        path = tmp_path / "data.bin"
        path.write_bytes(b"hello world")
        digest = "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
        engine.verify_sha256(path, digest, "test")

    def test_verify_sha256_mismatch_raises(self, tmp_path):
        path = tmp_path / "data.bin"
        path.write_bytes(b"hello world!")
        with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
            engine.verify_sha256(
                path,
                "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9",
                "test")

    def test_verify_sha256_invalid_digest_raises(self, tmp_path):
        path = tmp_path / "data.bin"
        path.write_bytes(b"hello")
        with pytest.raises(RuntimeError, match="invalid expected SHA-256"):
            engine.verify_sha256(path, "not-a-digest", "test")


class TestDownloadFile:
    def test_rejects_plain_http(self, tmp_path):
        with pytest.raises(ValueError, match="insecure transport"):
            engine.download_file("http://example.com/x.zip", tmp_path / "x.zip")

    def test_checksum_mismatch_removes_file(self, tmp_path, monkeypatch):
        dest = tmp_path / "x.zip"
        calls = []

        class _FakeResp:
            headers = {"content-length": "3"}
            url = "https://example.com/x.zip"
            status_code = 200

            def raise_for_status(self):
                return None

            def iter_content(self, chunk_size=8192):
                return [b"abc"]

        def fake_get(url, stream=True, timeout=30, headers=None):
            calls.append(url)
            return _FakeResp()

        monkeypatch.setattr(engine.requests, "get", fake_get)
        with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
            engine.download_file(
                "https://example.com/x.zip", dest,
                expected_sha256="b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9")
        assert not dest.exists()
        assert not dest.with_suffix(".part").exists()

    def test_checksum_match_succeeds(self, tmp_path, monkeypatch):
        dest = tmp_path / "x.zip"
        data = b"hello world"

        class _FakeResp:
            headers = {"content-length": str(len(data))}
            url = "https://example.com/x.zip"
            status_code = 200

            def raise_for_status(self):
                return None

            def iter_content(self, chunk_size=8192):
                return [data]

        monkeypatch.setattr(engine.requests, "get",
                            lambda url, stream=True, timeout=30, headers=None: _FakeResp())
        ok = engine.download_file(
            "https://example.com/x.zip", dest,
            expected_sha256="b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9")
        assert ok is True
        assert dest.read_bytes() == data

    def test_resumes_from_existing_part_file(self, tmp_path, monkeypatch):
        dest = tmp_path / "model.gguf"
        part = dest.with_suffix(".part")
        part.write_bytes(b"hello ")
        seen_headers = []

        class _FakeResp:
            headers = {"content-length": "6", "content-range": "bytes 6-11/12"}
            url = "https://example.com/model.gguf"
            status_code = 206

            def raise_for_status(self):
                return None

            def iter_content(self, chunk_size=8192):
                return [b"world!"]

        def fake_get(url, stream=True, timeout=30, headers=None):
            seen_headers.append(headers or {})
            return _FakeResp()

        monkeypatch.setattr(engine.requests, "get", fake_get)
        progress = []
        ok = engine.download_file(
            "https://example.com/model.gguf", dest,
            progress_callback=lambda done, total: progress.append((done, total)),
        )
        assert ok is True
        assert dest.read_bytes() == b"hello world!"
        assert seen_headers[0].get("Range") == "bytes=6-"
        assert progress[-1] == (12, 12)

    def test_transport_failure_keeps_part_for_resume(self, tmp_path, monkeypatch):
        dest = tmp_path / "model.gguf"

        class _FakeResp:
            headers = {"content-length": "6"}
            url = "https://example.com/model.gguf"
            status_code = 200

            def raise_for_status(self):
                return None

            def iter_content(self, chunk_size=8192):
                yield b"hel"
                raise ConnectionError("dropped")

        monkeypatch.setattr(engine.requests, "get",
                            lambda url, stream=True, timeout=30, headers=None: _FakeResp())
        with pytest.raises(ConnectionError):
            engine.download_file("https://example.com/model.gguf", dest)
        assert not dest.exists()
        assert dest.with_suffix(".part").read_bytes() == b"hel"


# ---------------------------------------------------------------------------
# configure_llamacpp_install (config wiring)
# ---------------------------------------------------------------------------

@pytest.fixture
def restore_config():
    backup = copy.deepcopy(engine.config.get("model", {}))
    yield
    engine.config["model"] = copy.deepcopy(backup)


@pytest.fixture
def silent_save(monkeypatch):
    monkeypatch.setattr(engine, "save_config", lambda: None)


class TestConfigureLlamaCppInstall:

    def test_wires_default_runtime(self, tmp_path, monkeypatch, restore_config, silent_save):
        gguf = tmp_path / "qwen2-vl-7b-q4_k_m.gguf"
        engine.configure_llamacpp_install(
            "qwen2.5vl:7b", gguf, mmproj_path=tmp_path / "mmproj.gguf", make_default=True)
        llamacpp = engine.config["model"]["llamacpp"]
        assert llamacpp["gguf_name"] == "qwen2.5vl:7b"
        assert llamacpp["gguf_path"] == str(gguf)
        assert llamacpp["mmproj_path"].endswith("mmproj.gguf")
        assert engine.config["model"]["providers"]["llamacpp"]["selected_model"] == "qwen2.5vl:7b"
        assert engine.config["model"]["name"] == "qwen2.5vl:7b"
        assert engine.config["model"]["text_model"] == "qwen2.5vl:7b"
        assert engine.config["model"]["last_provider"] == "llamacpp"

    def test_non_default_keeps_provider(self, tmp_path, monkeypatch, restore_config, silent_save):
        engine.configure_llamacpp_install("qwen2.5:3b", tmp_path / "text.gguf",
                                          make_default=False)
        assert engine.config["model"]["providers"]["llamacpp"]["selected_model"] == "qwen2.5:3b"


# ---------------------------------------------------------------------------
# Wizard plan (bootstrap._build_plan) — always llama.cpp runtime
# ---------------------------------------------------------------------------

class TestLlamaBuildPlan:
    def test_plan_uses_llamacpp_runtime(self, monkeypatch, tmp_path):
        import bootstrap
        # Point at a nonexistent exe: _build_plan() checks LLAMACPP_EXE.exists()
        # before the (mocked) PATH lookup, so a real install on the test
        # machine would otherwise flip the expected "download" status.
        monkeypatch.setattr(bootstrap, "LLAMACPP_EXE", tmp_path / "nope" / "llama-server.exe")
        monkeypatch.setattr(bootstrap, "_resolve_binary_path", lambda name: None)
        monkeypatch.setattr(bootstrap, "_installed_models", lambda: set())
        monkeypatch.setattr(bootstrap, "_llamacpp_gguf_paths",
                            lambda name: (tmp_path / "x.gguf", tmp_path / "y.gguf"))
        plan = bootstrap._build_plan(
            ["videos"], {"ffmpeg", "exiftool", "vision_model", "whisper"},
            {"vision": "qwen2.5vl:7b"})
        labels = [p["label"] for p in plan]
        assert "llama.cpp runtime (AI server)" in labels
        assert "Ollama runtime" not in labels
        runtime_row = next(p for p in plan if p["label"].startswith("llama.cpp"))
        assert runtime_row["status"] == "download"
        vision_row = next(p for p in plan if p["label"] == "Vision AI model")
        assert vision_row["status"] == "download"


# ---------------------------------------------------------------------------
# ensure_llamacpp_server lifecycle
# ---------------------------------------------------------------------------

class TestEnsureLlamaCppServer:
    def test_already_running_returns_true(self, monkeypatch):
        monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
        assert engine.ensure_llamacpp_server() is True

    def test_no_binary_returns_false(self, monkeypatch):
        monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: False)
        monkeypatch.setattr(engine, "_resolve_binary_path",
                            lambda name: None if name == engine.LLAMACPP_SERVER_EXE else "x")
        assert engine.ensure_llamacpp_server() is False

    def test_binary_but_missing_gguf_returns_false(self, tmp_path, monkeypatch, restore_config, silent_save):
        monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: False)
        monkeypatch.setattr(engine, "_resolve_binary_path",
                            lambda name: "C:/tools/llama-server.exe" if name == "llama-server.exe" else None)
        engine.config["model"]["llamacpp"] = {"gguf_path": str(tmp_path / "missing.gguf")}
        assert engine.ensure_llamacpp_server() is False

    def test_launches_with_safe_creationflags_and_stdin(self, tmp_path, monkeypatch, restore_config, silent_save):
        """llama-server is a console exe spawned from a windowed parent.

        It must be launched with CREATE_NO_WINDOW alone (never DETACHED_PROCESS,
        which makes Windows ignore the no-window flag and can refuse to open the
        exe) and with stdin redirected (a console child inheriting an invalid
        stdin handle fails with [Error 6]).
        """
        gguf = tmp_path / "model.gguf"
        gguf.write_bytes(b"\x00")
        running = [False]

        def fake_running():
            if not running[0]:
                running[0] = True
                return False
            return True

        monkeypatch.setattr(engine, "_llamacpp_server_running", fake_running)
        monkeypatch.setattr(engine, "_resolve_binary_path",
                            lambda name: "C:/tools/llama-server.exe" if name == "llama-server.exe" else None)
        monkeypatch.setattr(engine, "LOG_DIR", tmp_path)
        engine.config["model"]["llamacpp"] = {"gguf_path": str(gguf), "gguf_name": "", "mmproj_path": ""}

        with patch("engine.subprocess.Popen") as mock_popen:
            assert engine.ensure_llamacpp_server(timeout=10) is True

        _, kwargs = mock_popen.call_args
        assert kwargs["creationflags"] == engine._NO_WINDOW
        detach = getattr(engine.subprocess, "DETACHED_PROCESS", None)
        assert detach is None or not (kwargs["creationflags"] & detach)
        assert kwargs["stdin"] == engine.subprocess.DEVNULL
        assert kwargs["stderr"] is not engine.subprocess.DEVNULL


# ---------------------------------------------------------------------------
# LlamaCppProvider OpenAI-compatible text + override path
# ---------------------------------------------------------------------------

class TestLlamaCppPromptPaths:
    def setup_method(self):
        self.prov = engine.LlamaCppProvider()
        self.prov.api_key = "local"

    @patch("engine.openai.OpenAI")
    def test_text_analysis_hits_chat_endpoint(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "quarterly_report", "category": "reports", '
            '"description": "Q3", "tags": ["report"], '
            '"overall_visual_summary": "A report.", "suggested_category": "reports"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        result = self.prov.analyze_text("Some document text")
        assert result["ok"] is True
        assert result["data"]["new_filename"] == "quarterly_report"
        sent = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        assert sent[0]["type"] == "text"
        assert "Some document text" in sent[0]["text"]

    def test_text_no_api_key(self):
        self.prov.api_key = ""
        result = self.prov.analyze_text("doc")
        assert result["error"] == "api_key_missing"

    @patch("engine.openai.OpenAI")
    def test_analyze_honors_prompt_override(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"new_filename": "clip", "category": "general", "description": "d", '
            '"tags": [], "overall_visual_summary": "s", "suggested_category": "aerial_drone"}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_client.chat.completions.create.return_value = mock_response
        result = self.prov.analyze("base64", verbose=False, prompt_override="MY CUSTOM CONTEXT")
        assert result["ok"] is True
        sent = mock_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        text = next(p for p in sent if p["type"] == "text")
        assert text["text"] == "MY CUSTOM CONTEXT"

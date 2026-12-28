"""Per-asset prompt-profile auto-routing (documents/spreadsheets/audio)."""

from __future__ import annotations

import json
from pathlib import Path

import engine
from server.routes import analysis as analysis_route


def _run(files, profile, monkeypatch, extract=lambda p, kind, notices=None: "payload"):
    """Run ``run_analysis`` with extraction + AI stubbed, capturing profiles."""
    seen: list[tuple[str, str]] = []

    def fake_asset(preview, **kwargs):
        seen.append((preview, engine.get_active_profile()))
        return {"ok": True, "data": {"new_filename": "x", "suggested_category": "uncategorized"}}

    def fake_doc(preview, **kwargs):
        seen.append((preview, engine.get_active_profile()))
        return {"ok": True, "data": {"new_filename": "x", "suggested_category": "uncategorized"}}

    # run_analysis() persists the selected profile; keep the real config.json
    # untouched so a test that flips auto_route cannot leak to disk.
    monkeypatch.setattr(engine, "save_config", lambda: None)
    monkeypatch.setattr(engine, "_llamacpp_server_running", lambda: True)
    monkeypatch.setattr(analysis_route, "_extract", extract)
    monkeypatch.setattr(engine, "analyze_asset_with_ai", fake_asset)
    monkeypatch.setattr(engine, "analyze_document_with_ai", fake_doc)
    out = analysis_route.run_analysis([str(f) for f in files], profile, {})
    return out, seen


class TestAssetKind:
    def test_visual_and_text_kinds(self):
        cases = {
            "a.mp4": "video",
            "b.jpg": "image",
            "c.pdf": "document",
            "d.rtf": "document",
            "e.md": "document",
            "f.csv": "spreadsheet",
            "g.xlsx": "spreadsheet",
            "h.mp3": "audio",
            "i.wav": "audio",
        }
        for name, expected in cases.items():
            assert engine.asset_kind(name) == expected, name

    def test_unknown_extension_is_image(self):
        assert engine.asset_kind("mystery.bin") == "image"


class TestResolveProfile:
    def test_visual_keeps_selection(self):
        assert engine.resolve_profile_for_path("clip.mp4", "cinematography") == "cinematography"

    def test_document_routes_to_document_naming(self):
        assert engine.resolve_profile_for_path("report.pdf", "cinematography") == "document_naming"

    def test_spreadsheet_routes_to_spreadsheet_naming(self):
        assert engine.resolve_profile_for_path("sheet.csv", "cinematography") == "spreadsheet_naming"

    def test_audio_routes_to_audio_naming(self):
        assert engine.resolve_profile_for_path("track.mp3", "cinematography") == "audio_naming"

    def test_routing_disabled_keeps_selection(self):
        for name in ("report.pdf", "sheet.csv", "track.mp3"):
            assert (
                engine.resolve_profile_for_path(name, "cinematography", auto_route=False)
                == "cinematography"
            )

    def test_unknown_selection_falls_back_to_active(self):
        active = engine.get_active_profile()
        assert engine.resolve_profile_for_path("clip.mp4", "does_not_exist") == active
        assert engine.resolve_profile_for_path("clip.mp4", None) == active

    def test_auto_route_config_default_is_on(self):
        assert engine.auto_route_enabled() is True


class TestProfileScope:
    def test_scope_changes_and_restores_active(self):
        original = engine.get_active_profile()
        with engine.profile_scope("document_naming"):
            assert engine.get_active_profile() == "document_naming"
        assert engine.get_active_profile() == original

    def test_scope_unknown_profile_is_a_no_op(self):
        original = engine.get_active_profile()
        with engine.profile_scope("nope_not_a_profile") as effective:
            assert effective == original
            assert engine.get_active_profile() == original
        assert engine.get_active_profile() == original

    def test_scope_does_not_persist(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(engine, "save_config", lambda: calls.append(1))
        with engine.profile_scope("audio_naming"):
            pass
        assert calls == []

    def test_categories_come_from_scoped_profile(self):
        with engine.profile_scope("document_naming"):
            assert "invoices" in engine.get_active_categories()
        with engine.profile_scope("audio_naming"):
            assert "voiceover" in engine.get_active_categories()
            assert "invoices" not in engine.get_active_categories()

    def test_prompt_includes_profile_categories(self):
        with engine.profile_scope("document_naming"):
            assert '"invoices"' in engine.get_active_prompt()


class TestFilenameStyleBlock:
    MEDIA_PROFILES = (
        "general_balanced",
        "general_broll",
        "cinematography",
        "motion_overlays",
        "religious_landmarks",
    )

    def test_media_profiles_get_block_exactly_once(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert prompt.count(engine.FILENAME_STYLE_BLOCK) == 1, name

    def test_text_profiles_get_no_media_blocks(self):
        for name in ("document_naming", "spreadsheet_naming", "audio_naming"):
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
                own = engine.get_profile_prompt(name)
            assert prompt.startswith(own), name
            assert prompt == own + engine.TEXT_STYLE_BLOCK, name
            assert engine.FILENAME_STYLE_BLOCK not in prompt, name
            assert engine.CATEGORY_HINT_BLOCK not in prompt, name

    def test_block_comes_after_category_constraint(self):
        with engine.profile_scope("motion_overlays"):
            prompt = engine.get_active_prompt()
        assert prompt.index("ALLOWED CATEGORIES") < prompt.index(engine.FILENAME_STYLE_BLOCK)

    def test_block_does_not_duplicate_existing_prompt_text(self):
        # Additive only: the profile's own text is still present, just once.
        with engine.profile_scope("motion_overlays"):
            prompt = engine.get_active_prompt()
            own = engine.get_profile_prompt("motion_overlays")
        assert prompt.startswith(own)

    MULTI_FRAME_HINT = "frames from the SAME short clip"

    def test_media_profiles_get_multi_frame_hint_exactly_once(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert prompt.count(self.MULTI_FRAME_HINT) == 1, name

    def test_text_profiles_get_no_multi_frame_hint(self):
        for name in ("document_naming", "spreadsheet_naming", "audio_naming"):
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert self.MULTI_FRAME_HINT not in prompt, name

    def test_alphabet_and_length_rule_present(self):
        block = engine.FILENAME_STYLE_BLOCK
        assert "lowercase ASCII letters, digits and underscores only" in block
        assert "60 characters" in block
        assert "never cut a word in half" in block

    # One phrase per naming-discipline rule added to the shared block: places are
    # never invented, near-empty frames name what is there, the subject leads,
    # a scene with several objects names what it is about, and stray numbers are
    # dropped.
    NAMING_RULES = (
        "Name a place only when it is clearly identifiable",
        "When almost nothing is visible, name the one thing that is there",
        "Put the main subject first, then qualifiers",
        "When several objects share the frame, name the subject the scene is about, "
        "not merely the largest or brightest object",
        "Drop index numbers and timestamps unless the number is the subject",
    )

    def test_naming_rules_appear_exactly_once(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            for rule in self.NAMING_RULES:
                assert prompt.count(rule) == 1, (name, rule)

    def test_text_profiles_get_no_naming_rules(self):
        for name in ("document_naming", "spreadsheet_naming", "audio_naming"):
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            for rule in self.NAMING_RULES:
                assert rule not in prompt, (name, rule)

    EXAMPLE_PAIRS = (
        "abstract_art_neon_concentric_rings -> neon_pink_ring",
        "smoke_explosion_fireball -> white_smoke_ring",
        "abstract_red_particles_sphere -> red_bokeh_splatter",
        "white_wings_black_background -> white_feather_wings",
        "particles_dust_falling_rain -> falling_white_streaks",
    )

    def test_example_pairs_appear_exactly_once(self):
        with engine.profile_scope("motion_overlays"):
            prompt = engine.get_active_prompt()
        for pair in self.EXAMPLE_PAIRS:
            assert prompt.count(pair) == 1, pair

    def test_text_profiles_get_no_examples(self):
        for name in ("document_naming", "spreadsheet_naming", "audio_naming"):
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            for pair in self.EXAMPLE_PAIRS:
                assert pair not in prompt, (name, pair)


class TestTextStyleBlock:
    TEXT_PROFILES = ("document_naming", "spreadsheet_naming", "audio_naming")
    MEDIA_PROFILES = TestFilenameStyleBlock.MEDIA_PROFILES

    def test_text_profiles_get_block_exactly_once(self):
        for name in self.TEXT_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert prompt.count(engine.TEXT_STYLE_BLOCK) == 1, name

    def test_media_profiles_never_get_block(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert engine.TEXT_STYLE_BLOCK not in prompt, name

    def test_media_block_is_unchanged(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
                own = engine.get_profile_prompt(name)
            expected = own + engine.FILENAME_STYLE_BLOCK + engine.CATEGORY_HINT_BLOCK
            assert prompt == expected, name

    def test_block_wording(self):
        block = engine.TEXT_STYLE_BLOCK
        assert "Write the filename and the summary in English" in block
        assert "another language" in block
        assert "Keep proper nouns (people, places, book titles)" in block
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        assert len(lines) <= 2, lines


class TestPromptContent:
    """The media prompts tell the truth about people and keep the defaults in sync."""

    CHANGED_PROFILES = TestFilenameStyleBlock.MEDIA_PROFILES

    def test_no_profile_claims_no_humans(self):
        for name in engine.config["prompt_profiles"]["profiles"]:
            assert "NO humans" not in engine.get_profile_prompt(name), name

    def test_privacy_guidance_replaces_the_false_premise(self):
        for name in self.CHANGED_PROFILES:
            prompt = engine.get_profile_prompt(name)
            assert "never name or identify anyone" in prompt, name

    def test_config_and_default_carry_the_same_prompts(self):
        root = Path(__file__).resolve().parent.parent
        live = json.loads((root / "config.json").read_text(encoding="utf-8"))
        default = json.loads((root / "config.default.json").read_text(encoding="utf-8"))
        live_profiles = live["prompt_profiles"]["profiles"]
        default_profiles = default["prompt_profiles"]["profiles"]
        for name in self.CHANGED_PROFILES:
            assert live_profiles[name]["prompt"] == default_profiles[name]["prompt"], name


class TestCategoryHintBlock:
    MEDIA_PROFILES = TestFilenameStyleBlock.MEDIA_PROFILES

    def test_media_profiles_get_hints_exactly_once(self):
        for name in self.MEDIA_PROFILES:
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert prompt.count(engine.CATEGORY_HINT_BLOCK) == 1, name

    def test_text_profiles_get_no_hints(self):
        for name in ("document_naming", "spreadsheet_naming", "audio_naming"):
            with engine.profile_scope(name):
                assert engine.CATEGORY_HINT_BLOCK not in engine.get_active_prompt(), name

    def test_hints_use_real_hue_words(self):
        block = engine.FILENAME_STYLE_BLOCK
        for word in ("pink", "cyan", "magenta", "teal", "violet"):
            assert word in block, word

    CONFUSABLE_PAIRS = (
        "geometric_elements vs animated_icons vs abstract_art",
        "particles_dust vs light_leaks_bokeh",
        "fire_smoke_explosions vs particles_dust",
        "background_plates vs abstract_art",
        "logo_stings vs text_overlays",
    )

    def test_confusable_neighbour_lines_present(self):
        block = engine.CATEGORY_HINT_BLOCK
        for pair in self.CONFUSABLE_PAIRS:
            assert pair in block, pair

    def test_self_check_present(self):
        block = engine.CATEGORY_HINT_BLOCK
        assert "SELF-CHECK" in block
        assert "exactly one item" in block
        assert "repeat none of its words" in block
        assert "every noun" in block

    ENERGY_HINT = "Electric arcs, lightning, plasma and energy waves"

    def test_energy_hint_routes_to_an_existing_category_once(self):
        """Electricity has a home: abstract_art, never fire_smoke_explosions."""
        block = engine.CATEGORY_HINT_BLOCK
        assert block.count(self.ENERGY_HINT) == 1
        line = next(ln for ln in block.splitlines() if self.ENERGY_HINT in ln)
        assert "abstract_art" in line
        assert "fire_smoke_explosions" in line
        assert "abstract_art" in engine.config["allowed_categories"]


class TestPromptConsistency:
    """One category list, shared tag/role rules, and live/default parity."""

    def _profiles(self):
        return tuple(engine.config["prompt_profiles"]["profiles"])

    def test_allowed_categories_header_appears_exactly_once(self):
        for name in self._profiles():
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
            assert prompt.count("ALLOWED CATEGORIES") == 1, name

    def test_every_allowed_category_is_present(self):
        for name in self._profiles():
            with engine.profile_scope(name):
                prompt = engine.get_active_prompt()
                allowed = engine.get_active_categories()
            for category in allowed:
                assert f'"{category}"' in prompt, (name, category)

    def test_tag_rules_present(self):
        block = engine.FILENAME_STYLE_BLOCK
        assert "At most 8 tags, lowercase, no duplicates" in block
        assert '"abstract", "background", "video", "clip", "image"' in block
        assert "Prefer concrete words" in block
        assert "complement the filename instead of repeating it" in block

    def test_topic_and_description_roles_present(self):
        block = engine.FILENAME_STYLE_BLOCK
        assert "topic is the single most salient subject" in block
        assert "never repeat the same words in topic, description and new_filename" in block

    def test_config_and_default_agree_on_every_profile_prompt(self):
        root = Path(__file__).resolve().parent.parent
        live = json.loads((root / "config.json").read_text(encoding="utf-8"))
        default = json.loads((root / "config.default.json").read_text(encoding="utf-8"))
        live_profiles = live["prompt_profiles"]["profiles"]
        default_profiles = default["prompt_profiles"]["profiles"]
        assert set(live_profiles) == set(default_profiles)
        for name, profile in live_profiles.items():
            assert profile["prompt"] == default_profiles[name]["prompt"], name


class TestRunAnalysisRouting:
    def test_mixed_batch_uses_routed_profiles(self, tmp_path, monkeypatch):
        img = tmp_path / "clip.jpg"
        img.write_bytes(b"x")
        pdf = tmp_path / "report.pdf"
        pdf.write_bytes(b"x")
        xls = tmp_path / "sheet.xlsx"
        xls.write_bytes(b"x")
        mp3 = tmp_path / "track.mp3"
        mp3.write_bytes(b"x")

        out, seen = _run([img, pdf, xls, mp3], "cinematography", monkeypatch)

        assert [p for _, p in seen] == [
            "cinematography",
            "document_naming",
            "spreadsheet_naming",
            "audio_naming",
        ]
        assert [a["profile"] for a in out] == [
            "cinematography",
            "document_naming",
            "spreadsheet_naming",
            "audio_naming",
        ]

    def test_routed_profile_does_not_leak_into_active(self, tmp_path, monkeypatch):
        # run_analysis() persists the profile the user selected; routing must not
        # leave the active profile on the document profile afterwards.
        monkeypatch.setattr(engine, "save_config", lambda: None)
        pdf = tmp_path / "report.pdf"
        pdf.write_bytes(b"x")
        _run([pdf], "cinematography", monkeypatch)
        assert engine.get_active_profile() == "cinematography"

    def test_routing_off_uses_selected_profile_for_all(self, tmp_path, monkeypatch):
        monkeypatch.setitem(engine.config["prompt_profiles"], "auto_route", False)
        pdf = tmp_path / "report.pdf"
        pdf.write_bytes(b"x")
        mp3 = tmp_path / "track.mp3"
        mp3.write_bytes(b"x")

        out, seen = _run([pdf, mp3], "cinematography", monkeypatch)

        assert [p for _, p in seen] == ["cinematography", "cinematography"]
        assert [a["profile"] for a in out] == ["cinematography", "cinematography"]

"""Tests for the engine_naming leaf module and its engine facade."""

import engine
import engine_naming


def test_validate_category_uses_explicit_allowed_list():
    """validate_category accepts/rejects against the list passed in, not config."""
    allowed = {"x"}

    assert engine_naming.validate_category("x", allowed_categories=allowed) == ("x", False)
    assert engine_naming.validate_category("X", allowed_categories=allowed) == ("x", False)
    assert engine_naming.validate_category("y", allowed_categories=allowed) == ("uncategorized", True)
    assert engine_naming.validate_category(None, allowed_categories=allowed) == ("uncategorized", True)


def test_facade_validate_category_reads_active_list_at_call_time(monkeypatch):
    """engine.validate_category follows the active categories on every call."""
    monkeypatch.setattr(engine, "get_active_categories", lambda: ("only_this",))
    assert engine.validate_category("only_this") == ("only_this", False)
    assert engine.validate_category("something_else") == ("uncategorized", True)

    # Rebinding the active list changes the result without recreating the wrapper.
    monkeypatch.setattr(engine, "get_active_categories", lambda: ("something_else",))
    assert engine.validate_category("only_this") == ("uncategorized", True)
    assert engine.validate_category("something_else") == ("something_else", False)


def test_facade_reexports_leaf_functions():
    """engine re-exports the leaf functions by assignment, keeping identity."""
    assert engine.sanitize_name is engine_naming.sanitize_name
    assert engine.normalize_category is engine_naming.normalize_category

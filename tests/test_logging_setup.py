"""Logging setup: bounded rotating file handler for the JSONL application log."""

import logging
from logging.handlers import RotatingFileHandler

import engine


def _close_handlers(logger: logging.Logger) -> None:
    """Release file handles so Windows can delete the temp directory."""
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)


class TestSetupLogging:
    def test_handler_is_rotating_with_explicit_caps(self, tmp_path, monkeypatch):
        monkeypatch.setattr(engine, "LOG_DIR", tmp_path)

        logger = engine.setup_logging()
        try:
            assert len(logger.handlers) == 1
            handler = logger.handlers[0]
            assert isinstance(handler, RotatingFileHandler)
            assert engine.LOG_MAX_BYTES == 5_000_000
            assert engine.LOG_BACKUP_COUNT == 3
            assert handler.maxBytes == 5_000_000
            assert handler.backupCount == 3
        finally:
            _close_handlers(logger)

    def test_resetup_replaces_the_previous_handler(self, tmp_path, monkeypatch):
        monkeypatch.setattr(engine, "LOG_DIR", tmp_path)

        logger = engine.setup_logging()
        first = logger.handlers[0]
        engine.setup_logging()
        try:
            assert len(logger.handlers) == 1
            assert logger.handlers[0] is not first
            assert first.stream is None  # closed, not leaked
        finally:
            _close_handlers(logger)

    def test_tiny_cap_rotates_and_keeps_bounded_backups(self, tmp_path, monkeypatch):
        monkeypatch.setattr(engine, "LOG_DIR", tmp_path)
        monkeypatch.setattr(engine, "LOG_MAX_BYTES", 512)
        monkeypatch.setattr(engine, "LOG_BACKUP_COUNT", 2)

        logger = engine.setup_logging()
        try:
            for index in range(50):
                logger.info("line %03d %s", index, "x" * 40)
            logger.handlers[0].flush()

            files = list(tmp_path.glob("*.jsonl*"))
            backups = [p for p in files if p.name.rsplit(".", 1)[-1].isdigit()]
            assert backups, "expected at least one rotated backup"
            # Active file + backupCount backups; nothing unbounded.
            assert len(files) <= 1 + 2
            assert sum(p.stat().st_size for p in files) < 512 * 4
        finally:
            _close_handlers(logger)

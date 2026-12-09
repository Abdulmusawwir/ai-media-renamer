"""Write the frontend WebSocket event types from ``server/events.py``.

Dev-time only. The committed ``frontend/src/api/wsEvents.ts`` is checked by
``tests/test_ws_event_schema.py``, so a model change without regeneration
fails CI.

Usage:
    python scripts/export_ws_events.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.events import render_typescript  # noqa: E402  (after sys.path setup)


def main() -> None:
    out = ROOT / "frontend" / "src" / "api" / "wsEvents.ts"
    out.write_text(render_typescript(), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()

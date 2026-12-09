"""Write the FastAPI OpenAPI schema to ``frontend/openapi.json``.

Dev-time only: the frontend generates its API types from this file
(``npm run gen:api`` in ``frontend/``). A pytest snapshot check keeps the
committed file in sync with the backend, so contract changes cannot drift.

Usage:
    python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.main import app  # noqa: E402  (after sys.path setup)


def main() -> None:
    out = ROOT / "frontend" / "openapi.json"
    schema = app.openapi()
    out.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

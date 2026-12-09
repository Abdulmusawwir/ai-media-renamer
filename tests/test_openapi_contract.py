"""The committed OpenAPI snapshot must match the live FastAPI schema.

``frontend/src/api/schema.d.ts`` is generated from ``frontend/openapi.json``;
if this test fails, run ``python scripts/export_openapi.py`` at the repo root
and then ``npm run gen:api`` in ``frontend/``.
"""

import json
from pathlib import Path

from server.main import app

SNAPSHOT = Path(__file__).resolve().parent.parent / "frontend" / "openapi.json"


def test_openapi_snapshot_is_current():
    committed = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    live = json.loads(json.dumps(app.openapi(), sort_keys=True))
    assert committed == live, (
        "frontend/openapi.json is stale - run `python scripts/export_openapi.py` "
        "then `npm run gen:api` in frontend/"
    )

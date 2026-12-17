import json
from pathlib import Path

from bugpilot_api.main import app

destination = Path("apps/web/generated/openapi.json")
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(json.dumps(app.openapi(), indent=2), encoding="utf-8")

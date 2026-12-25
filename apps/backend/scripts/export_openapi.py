"""Write the API's OpenAPI schema to apps/web/openapi.json (input for the frontend's generated types).

Usage: python scripts/export_openapi.py [output]   (default: ../web/openapi.json)
"""
import json
import sys
from pathlib import Path

# Import the source tree next to this script, not an installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from projectboard.main import app  # noqa: E402

target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "web" / "openapi.json"
target.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
print(target)

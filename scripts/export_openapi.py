"""Write the server's OpenAPI document (the source of the TypeScript types).

Usage: python scripts/export_openapi.py web/openapi.json
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings


def build() -> str:
    with tempfile.TemporaryDirectory() as home:
        app = create_app(load_settings({"VT_HOME": home}), web_dist=Path(home) / "none")
        return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "web/openapi.json")
    target.write_text(build())
    sys.stdout.write(f"wrote {target}\n")

"""Write the list of CLI commands the clients may run (the allow-list of the desktop app).

Usage: python scripts/export_cli_commands.py [PATH]   (default: apps/desktop/src-tauri/allowlist.json)
A test keeps the file in sync with the command registry.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from vector_trading.cli.main import root_command
from vector_trading.cli.runner import REGISTRY

DEFAULT = Path(__file__).resolve().parents[1] / "apps" / "desktop" / "src-tauri" / "allowlist.json"


def build() -> str:
    root_command()  # imports every command module
    rows = [
        {"name": s.name, "stream": s.stream}
        for s in sorted(REGISTRY.values(), key=lambda s: s.name)
        if s.gateway
    ]
    return json.dumps(rows, indent=2) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    target.write_text(build())
    print(f"wrote {target}")

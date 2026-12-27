"""Build the plugins that the Docker image and the desktop app include (Spec 37 section 16.6).

Usage: python scripts/bundle_plugins.py OUT [ROWS]

``ROWS`` (default: ``scripts/bundled_plugins.json``) has one row for each plugin: its ``id``, its
``version`` and the ``commit`` the plugin catalog lists for that version. Run it with the Python
that has ``vth`` installed: each package is installed there first, through the install of
``vth plugins install``. ``OUT`` is a new or empty folder, laid out as ``site-packages`` is: the
files of the plugins and the bundle record. A commit the catalog does not list stops the build and
writes nothing. Without rows nothing is read from the network.
"""

from __future__ import annotations

import sys
from pathlib import Path

from vector_trading.errors import VectorTradingError
from vector_trading.services import plugin_bundle

ROWS = Path(__file__).resolve().with_name("bundled_plugins.json")


def main(argv: list[str]) -> int:
    if len(argv) not in (1, 2):
        sys.stderr.write("usage: python scripts/bundle_plugins.py OUT [ROWS]\n")
        return 2
    rows = Path(argv[1]) if len(argv) == 2 else ROWS
    try:
        lines = plugin_bundle.build(
            plugin_bundle.read_rows(rows),
            Path(argv[0]).resolve(),
            notice=lambda line: print(line, file=sys.stderr),
        )
    except VectorTradingError as exc:
        sys.stderr.write(f"bundle: {exc}\n")
        return 1
    print(f"bundle: {len(lines)} plugins in {argv[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

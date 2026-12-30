"""When each version of a source was released: its root ``releases.json`` (Spec 41 section 15.5).

``{"schema": "vth.plugin.releases.v1", "released": {<id>: {<version>: "YYYY-MM-DDTHH:MM:SSZ"}}}``,
in UTC. The repository writes it beside ``index.json``. The times are kept apart from the lines of
the catalog, because a reviewed change is recognised by its line and a date must not void it.

The file is optional and only informs: what cannot be read as a time is left out, never an error.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any, Final

__all__ = ["RELEASES_BYTES", "RELEASES_PATH", "RELEASES_SCHEMA", "release_times"]

RELEASES_PATH: Final = "releases.json"
RELEASES_SCHEMA: Final = "vth.plugin.releases.v1"
#: The largest file that is read.
RELEASES_BYTES: Final = 1_000_000

_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _is_time(value: Any) -> bool:
    if not isinstance(value, str) or _TIME.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return False
    return True


def release_times(text: Any) -> dict[str, dict[str, str]]:
    """``{id: {version: time}}`` of the text of a ``releases.json``: empty when there is none or it
    is not one, and without each value that is not a time."""
    if not isinstance(text, str):
        return {}
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(document, dict) or document.get("schema") != RELEASES_SCHEMA:
        return {}
    released = document.get("released")
    if not isinstance(released, dict):
        return {}
    times = {
        plugin_id: {version: time for version, time in versions.items() if _is_time(time)}
        for plugin_id, versions in released.items()
        if isinstance(versions, dict)
    }
    return {plugin_id: versions for plugin_id, versions in times.items() if versions}

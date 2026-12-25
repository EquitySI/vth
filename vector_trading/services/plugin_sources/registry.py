"""The shipped list of sources (Spec 41 section 15.4).

The default repository is data, not code: ``vector_trading/data/plugin_sources.default.json``. The
list ships with the release; no command, route or file edits it at run time, there is no user
sources file and nothing a person installs can register a source. ``sources()`` is the one reader
of it, so the commands and the routes name no repository.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import vector_trading
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources.base import PluginSource

__all__ = ["DEFAULT_LIST", "default_sources", "find_source", "parse_list", "sources"]

DEFAULT_LIST = Path(vector_trading.__file__).parent / "data" / "plugin_sources.default.json"
_KEYS = frozenset({"id", "url", "title"})
_ID = re.compile(r"[a-z0-9-]{1,32}")
_MAX_SOURCES = 16
_WHERE = "plugin_sources.default.json"


def parse_list(text: str) -> tuple[dict[str, str], ...]:
    """The entries ``{id, url, title}`` of the shipped list; ``ConfigError`` when it breaks a rule:
    a list of 1 to 16 objects with these keys only, a unique ``id`` of ``^[a-z0-9-]+$``, and an
    https ``url`` by the rule of Spec 37 section 4 (no user, password, query, fragment or dot
    segment)."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{_WHERE}: is not valid JSON ({exc}).") from exc
    if not isinstance(document, list) or not 0 < len(document) <= _MAX_SOURCES:
        raise ConfigError(f"{_WHERE}: must be a list of 1 to {_MAX_SOURCES} sources.")
    out: list[dict[str, str]] = []
    for index, raw in enumerate(document):
        at = f"{_WHERE}, [{index}]"
        if not isinstance(raw, dict) or set(raw) - _KEYS or not {"id", "url"} <= set(raw):
            raise ConfigError(f"{at}: must be an object with id and url, and title if you like.")
        source_id, url = raw["id"], raw["url"]
        title = raw.get("title", source_id)
        if not isinstance(source_id, str) or not _ID.fullmatch(source_id):
            raise ConfigError(f"{at}: id must match ^[a-z0-9-]+$ (at most 32).")
        if not isinstance(url, str):
            raise ConfigError(f"{at}: url must be text.")
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise ConfigError(f"{at}: title must be one line of 1 to 80 characters.")
        out.append({"id": source_id, "url": rules._check_url(url), "title": title.strip()})
    ids = [item["id"] for item in out]
    if len(set(ids)) != len(ids):
        raise ConfigError(f"{_WHERE}: repeats an id.")
    return tuple(out)


@lru_cache(maxsize=1)
def default_sources() -> tuple[PluginSource, ...]:
    """The sources of the shipped list, one object each so that its lock is shared."""
    # Imported here: the HTTP reader is needed only when a source is asked for, not by a command
    # that only names a tier.
    from vector_trading.services.plugin_sources.raw_source import RawSource

    entries = parse_list(DEFAULT_LIST.read_text(encoding="utf-8"))
    return tuple(RawSource(e["id"], e["url"], title=e["title"]) for e in entries)


def sources() -> tuple[PluginSource, ...]:
    """The sources the core reads, in order. Tests replace this one function."""
    return default_sources()


def find_source(source_id: str) -> PluginSource:
    """The source called ``source_id``; ``ConfigError`` when the list has none."""
    for source in sources():
        if source.id == source_id:
            return source
    known = ", ".join(source.id for source in sources())
    raise ConfigError(f"no plugin source is called {source_id[:40]!r}; known: {known}")

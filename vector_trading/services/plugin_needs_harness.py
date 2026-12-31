"""What of a home names a chat harness, for ``plugin_needs`` (Spec 37 section 16.3).

A bot, a schedule, a chat and the saved chat default each name one. The settings of a harness do
not count: they stay when its plugin goes, and nothing runs because of them. The home is read
through ``harness_registry.uses``; no plugin is imported and nothing is written.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Final

from vector_trading.errors import ConfigError
from vector_trading.services.settings import Settings

__all__ = ["here", "places", "using"]

#: The kind of ``plugin_needs.uses`` of each place that counts. ``agent`` is a bot that chats with
#: the harness; ``bot`` there is a command of a bot.
_KINDS: Final = {"bot": "agent", "schedule": "schedule", "chat": "chat", "default": "default"}
#: The words before the name of such a place.
_WORDS: Final = {"bot": "bot ", "schedule": "schedule ", "chat": "chat ", "default": ""}
#: How a store that could not be read is called.
_STORES: Final = {"settings": "the chat settings", "bots": "the bots", "chats": "the chats"}


def places(settings: Settings, _skip: Callable[[str], None]) -> Iterator[tuple[str, str, str]]:
    """``("harness", name, place)`` for each place that names a harness, as a reader of ``needs``.
    ``ConfigError`` at the end when a store could not be read."""
    from vector_trading.services.chat import harness_registry

    found, unread = harness_registry.uses(settings.home)
    for use in found:
        if use.what in _WORDS:
            yield "harness", use.harness, f"{_WORDS[use.what]}{use.place}"
    if unread:
        raise ConfigError(", ".join(_STORES[what] for what in unread))


def using(
    settings: Settings, names: frozenset[str], unread: Callable[[str], None]
) -> Iterator[tuple[str, str]]:
    """``(kind, name)`` of what uses one of ``names``: an ``agent``, a ``schedule``, a ``chat`` (its
    title) or the ``default`` (the name of the harness). ``unread`` is told what could not be
    read."""
    from vector_trading.services.chat import harness_registry

    found, failed = harness_registry.uses(settings.home)
    for use in found:
        if use.harness in names and use.what in _KINDS:
            yield _KINDS[use.what], use.harness if use.what == "default" else use.place
    for what in failed:
        unread(_STORES[what])


def here() -> frozenset[str]:
    """The harnesses the core or an installed package serves, by name."""
    from vector_trading.services.chat import harness_registry, harnesses

    return frozenset({*harnesses.KNOWN_DRIVERS, *harness_registry.installed_names()})

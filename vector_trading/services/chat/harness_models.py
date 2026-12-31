"""The list of models of a harness plugin, as the app shows it (Spec 29 section 10.8).

What a plugin gives are ``Model`` objects: of the program's command, of a file of the program or of
the class. Here they become the rows a person sees, with the default marked and the efforts filled
in. Nothing is started and nothing is read here, but by the plugin's own code.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from vector_trading.services.chat.drivers.base import ModelInfo, choose_default_model
from vector_trading.services.chat.harness_contract import ChatHarness, Model

__all__ = ["cached", "called", "checked", "parsed", "shown"]

logger = logging.getLogger(__name__)


def checked(models: Any) -> list[Model]:
    """The models a plugin gave, without what is none."""
    return [
        m
        for m in models
        if isinstance(m, Model)
        and isinstance(m.id, str)
        and m.id
        and (m.efforts is None or isinstance(m.efforts, (tuple, list)))
    ]


def parsed(harness: ChatHarness, text: str) -> list[Model]:
    """The models the plugin reads in ``text``; none when it cannot."""
    try:
        return checked(harness.parse_models(text)) if text else []
    except Exception as exc:
        logger.warning("harness %s: its plugin could not read the list of models", harness.name)
        logger.debug("harness %s: %s", harness.name, type(exc).__name__)
        return []


def shown(
    cls: type[ChatHarness],
    models: Sequence[Model],
    own: str | None,
    prefers: Callable[[str], bool] | None = None,
) -> list[ModelInfo]:
    """The rows of ``models``, with the model marked that a turn gets when it names none.

    That is ``own``, the model of the person's settings, which comes first when it is not listed;
    else the one of the class, when it is listed; else the one the program calls its default. With
    ``prefers``, for a class with ``live_default``, it is chosen from the list: a turn on a model
    that is not listed is refused."""
    default = own or cls.default_model
    if prefers is not None:
        default = choose_default_model([m.id for m in models], default, prefers)
    elif own and own not in {m.id for m in models}:
        models = [Model(own), *models]
    if default not in {m.id for m in models}:
        default = next((m.id for m in models if m.is_default is True), "")
    return [
        ModelInfo(
            m.id,
            m.name or m.id,
            m.description,
            m.id == default,
            list(cls.efforts if m.efforts is None or not cls.lists_efforts else m.efforts),
            m.context_window,
        )
        for m in models
    ]


def called(items: Sequence[ModelInfo], model: str) -> ModelInfo | None:
    """The listed model with the id ``model``, else, of those with that name, the one with the most
    efforts."""
    found = [m for m in items if m.id == model] or [m for m in items if m.name == model]
    return max(found, key=lambda m: len(m.reasoning_levels), default=None)


def cached(entry: Mapping[str, Any]) -> list[ModelInfo]:
    """The rows of an entry of ``models_cache.json``."""
    found = []
    for item in entry.get("items") or ():
        if isinstance(item, dict) and item.get("id"):
            window = item.get("context_window")
            found.append(
                ModelInfo(
                    str(item["id"]),
                    str(item.get("name") or item["id"]),
                    str(item.get("description") or ""),
                    bool(item.get("is_default")),
                    [str(level) for level in item.get("reasoning_levels") or ()],
                    window if isinstance(window, int) else None,
                )
            )
    return found

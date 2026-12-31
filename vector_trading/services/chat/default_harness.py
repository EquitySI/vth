"""The harness of a turn when neither the person, the schedule nor the bot names one (Spec 29
section 3.2). A named harness never comes here: it is strict and has no stand-in."""

from __future__ import annotations

from vector_trading.errors import ConfigError
from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.harnesses import (
    KNOWN_DRIVERS,
    ChatConfig,
    detect_harness,
    get_driver,
)

__all__ = ["chat_default", "default_harness"]


def chat_default(config: ChatConfig) -> str:
    """The chat default before anything is checked: the saved one, else the first known driver."""
    return config.default_harness or next(iter(KNOWN_DRIVERS))


def default_harness(config: ChatConfig) -> str:
    """The saved chat default, then the known drivers in the order of ``KNOWN_DRIVERS`` and the
    other installed plugins by name: the first that is enabled and found on this computer.

    A saved default whose plugin is not here is the answer all the same: its send says which plugin
    to install, and no other harness takes the turn. With none ready it is ``chat_default``, whose
    send then fails with the command that sets it up. A planned driver is never found.
    """
    first = chat_default(config)
    for name in dict.fromkeys((first, *KNOWN_DRIVERS, *harness_registry.installed_names())):
        h_cfg = config.harnesses.get(name)
        try:
            driver = get_driver(name)
        except ConfigError:
            if name == first:
                return first
            continue
        if h_cfg and not h_cfg.enabled:
            continue
        if detect_harness(driver, h_cfg)[0] is not None:
            return name
    return first

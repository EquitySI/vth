"""The harness of a turn when neither the person, the schedule nor the bot names one (Spec 29
section 3.2). A named harness never comes here: it is strict and has no stand-in."""

from __future__ import annotations

from vector_trading.services.chat.harnesses import KNOWN_DRIVERS, ChatConfig, detect_harness

__all__ = ["chat_default", "default_harness"]


def chat_default(config: ChatConfig) -> str:
    """The chat default before anything is checked: the saved one, else the first known driver."""
    return config.default_harness or next(iter(KNOWN_DRIVERS))


def default_harness(config: ChatConfig) -> str:
    """The saved chat default, then the known drivers in the order of ``KNOWN_DRIVERS``: the first
    that is enabled and found on this computer.

    With none ready it is ``chat_default``, whose send then fails with the command that sets it
    up. A planned driver is never found.
    """
    first = chat_default(config)
    for name in dict.fromkeys((first, *KNOWN_DRIVERS)):
        driver = KNOWN_DRIVERS.get(name)
        h_cfg = config.harnesses.get(name)
        if driver is None or (h_cfg and not h_cfg.enabled):
            continue
        if detect_harness(driver, h_cfg)[0] is not None:
            return name
    return first

"""The harness of a turn when neither the person, the schedule nor the bot names one (Spec 29
section 3.2). A named harness never comes here: it is strict and has no stand-in."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Final

from vector_trading.errors import ConfigError
from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.harnesses import ChatConfig, detect_harness, get_driver

__all__ = ["NONE_INSTALLED", "chat_default", "default_harness", "reported"]

#: What a person reads when no harness is installed and nothing names one.
NONE_INSTALLED: Final = (
    "No chat harness is installed. Run: vth plugins install --starter chat"  # Spec 37 section 16
)


def chat_default(config: ChatConfig) -> str | None:
    """The chat default before anything is checked: the saved one, else the first installed harness
    (``harness_registry.installed_names``), or ``None`` when there is neither."""
    return config.default_harness or next(iter(harness_registry.installed_names()), None)


def default_harness(config: ChatConfig, found: Collection[str] | None = None) -> str:
    """The saved chat default, else the first installed harness that is turned on and whose program
    is on this computer.

    A saved default is the answer whether it can run or not: its send says what it needs, and no
    other harness takes the turn. With none to run it is the first installed one, whose send fails
    with the command that sets it up, and with none installed ``ConfigError`` says what to install.
    ``found`` are the harnesses whose program was found already; else each one is looked for.
    """
    if config.default_harness:
        return config.default_harness
    first = chat_default(config)
    if first is None:
        raise ConfigError(NONE_INSTALLED)
    there: Callable[[str], bool] = (
        (lambda name: _found(config, name)) if found is None else (lambda name: name in found)
    )
    for name in harness_registry.installed_names():
        h_cfg = config.harnesses.get(name)
        if (h_cfg is None or h_cfg.enabled) and there(name):
            return name
    return first


def _found(config: ChatConfig, name: str) -> bool:
    try:
        driver = get_driver(name)
    except ConfigError:  # a package that does not run
        return False
    return detect_harness(driver, config.harnesses.get(name))[0] is not None


def reported(config: ChatConfig, found: Collection[str]) -> tuple[str | None, str | None]:
    """``(the default harness, None)``, or ``(None, what to install)``, for a list that shows it."""
    try:
        return default_harness(config, found), None
    except ConfigError as exc:
        return None, str(exc)

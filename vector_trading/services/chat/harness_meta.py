"""What a harness row of ``chat harnesses list`` adds for the agents' screens: the provider id,
the state on this computer, the models and efforts, the colour token and the default effort.

Nothing here starts a harness program. The models are the driver's own list when its CLI has no
model listing (claude: a fixed list; qwen: its settings file) and otherwise the list
``vth chat models NAME`` last cached (``models_source`` says which, ``none`` until that ran). The
efforts are the reasoning levels of those models. ``needs-login`` is known only from the last turn:
vth never runs a sign-in or status command, so a harness reads ``ready`` until a turn fails for its
sign-in.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.drivers import Driver
from vector_trading.services.chat.drivers.base import ModelInfo
from vector_trading.services.chat.harness_contract import is_harness_name
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    load_cached,
)

if TYPE_CHECKING:
    from vector_trading.services.chat.harnesses import ChatConfig, HarnessInfo

__all__ = [
    "STATES",
    "STATIC_MODELS",
    "check_effort",
    "meta",
    "missing_rows",
    "row_meta",
    "state_of",
]

#: The states of a provider: ready, installed but not signed in, or not found on this computer.
STATES = ("ready", "needs-login", "not-installed")
#: The harnesses whose models the driver knows without starting a program: claude's list is fixed,
#: qwen's comes from its settings file.
STATIC_MODELS = frozenset({"claude", "qwen"})
#: The sentences of a failed turn that mean the harness is not signed in (``turn_message``).
SIGN_IN_SENTENCES = frozenset({"Devin is not logged in. Run 'devin auth login' to authenticate."})


def state_of(
    status: str, last_turn: dict[str, Any] | None, signs: frozenset[str] = SIGN_IN_SENTENCES
) -> str:
    """The provider state of a harness row's ``status`` and last turn; ``signs`` are the sentences
    of a turn that failed because nobody is signed in."""
    if status in ("not_detected", "planned", "no_plugin"):
        return "not-installed"
    if last_turn and not last_turn["ok"] and last_turn.get("message") in signs:
        return "needs-login"
    return "ready"


def _hint(name: str, state: str, login_hint: str | None) -> str | None:
    if state == "needs-login":
        return f"Sign in on this PC: {login_hint}" if login_hint else "Sign it in on this PC."
    if state == "not-installed":
        return f"Not found on this computer: install {name}, then run vth chat harnesses list."
    return None


def _models(
    driver: Driver, path: str | None, version: str | None, cache_dir: Path
) -> tuple[list[ModelInfo], str]:
    if path is None:
        return [], "none"
    if getattr(driver, "static_models", driver.name in STATIC_MODELS):
        return list(driver.list_models(path, cache_dir=cache_dir).items), "static"
    key = driver.models_cache_key(path, version)
    entry, _stale = load_cached(get_model_cache_path(cache_dir), key, ttl=float("inf"))
    if entry is None or not isinstance(entry.get("items"), list):
        return [], "none"
    found = []
    for item in entry["items"]:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            levels = item.get("reasoning_levels") or []
            found.append(
                ModelInfo(
                    id=item["id"],
                    name=str(item.get("name") or item["id"]),
                    is_default=bool(item.get("is_default")),
                    reasoning_levels=[str(level) for level in levels if isinstance(level, str)],
                )
            )
    return found, "cache"


def meta(
    driver: Driver,
    status: str,
    path: str | None,
    version: str | None,
    last_turn: dict[str, Any] | None,
    login_hint: str | None,
    default_effort: str,
    cache_dir: Path,
) -> dict[str, Any]:
    """The fields a harness row gains (see the module text)."""
    cls = harness_registry.serving(driver.name)
    signs = SIGN_IN_SENTENCES if cls is None else frozenset(cls.sign_in_sentences)
    state = state_of(status, last_turn, signs)
    models, source = _models(driver, path, version, cache_dir)
    efforts = list(dict.fromkeys(level for m in models for level in m.reasoning_levels))
    row = {
        "provider_id": driver.name,
        "state": state,
        "hint": _hint(driver.name, state, login_hint),
        "models": [{"id": m.id, "name": m.name, "is_default": m.is_default} for m in models],
        "models_source": source,
        "efforts": efforts,
        "default_effort": default_effort,
        "color": _colour(driver.name),
    }
    if cls is not None:
        row["plugin"] = harness_registry.plugin_of(driver.name)
    return row


def _colour(name: str) -> str:
    """The colour token of a harness the app has a colour for, else the colour its plugin says."""
    from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

    cls = harness_registry.serving(name)
    return f"harness.{name}" if cls is None or name in KNOWN_DRIVERS else cls.colour


def _missing_meta(name: str, h_cfg: Any) -> dict[str, Any]:
    """The fields of the row of a harness whose plugin is not here: the plugin that has it, when
    one is known, and what a person can do."""
    provider = h_cfg.custom_provider if h_cfg is not None else None
    return {
        "provider_id": name,
        "state": "not-installed",
        "hint": harness_registry.missing(name),
        "models": [],
        "models_source": "none",
        "efforts": [],
        "default_effort": h_cfg.default_effort if h_cfg is not None else "",
        "color": f"harness.{name}",
        "plugin": harness_registry.plugin_of(name),
        "custom_provider": provider.to_dict() if provider is not None else None,
    }


def missing_rows(config: ChatConfig, here: set[str], home: Path | None) -> list[HarnessInfo]:
    """A row for each harness that has no driver here: one of a package that does not run, and one
    that a chat, a bot or a setting of this home names."""
    from vector_trading.services.chat.harnesses import HarnessInfo  # it imports this module

    named = {*config.harnesses, *harness_registry.installed_names()}
    named |= {config.default_harness} if config.default_harness else set()
    if home is not None:
        named |= {use.harness for use in harness_registry.uses(home)[0]}
    rows = []
    for name in sorted(name for name in named - here if is_harness_name(name)):
        h_cfg = config.harnesses.get(name)
        rows.append(
            HarnessInfo(
                name=name,
                display_name=name,
                status="no_plugin",
                detected=False,
                path=None,
                version=None,
                enabled=h_cfg.enabled if h_cfg else True,
                default_model=h_cfg.default_model if h_cfg else "",
                extra_args=h_cfg.extra_args if h_cfg else [],
                meta=_missing_meta(name, h_cfg),
            )
        )
    return rows


def row_meta(
    driver: Driver,
    status: str,
    path: str | None,
    version: str | None,
    turn: dict[str, Any] | None,
    h_cfg: Any,
    home: Path | None,
) -> dict[str, Any]:
    """:func:`meta` of a row of ``harnesses.list_harnesses``, and its ``custom_provider`` (the
    name, URL and key reference, never a key; Spec 29 section 2.4); nothing without a ``home``."""
    from vector_trading.services.chat.harnesses import get_chat_dir, login_hint

    if home is None:
        return {}
    effort = h_cfg.default_effort if h_cfg is not None else ""
    hint = login_hint(driver.name)
    provider = h_cfg.custom_provider if h_cfg is not None else None
    return {
        **meta(driver, status, path, version, turn, hint, effort, get_chat_dir(home)),
        "custom_provider": provider.to_dict() if provider is not None else None,
    }


def check_effort(home: Path, name: str, effort: str) -> None:
    """Refuse an effort the harness's known models do not take; with no known list (the
    models were not listed yet) every effort is taken and the harness judges it."""
    from vector_trading.errors import ConfigError
    from vector_trading.services.chat.harnesses import (
        detect_harness,
        driver_at_home,
        get_chat_dir,
        get_config_path,
        get_driver,
        load_config,
    )

    driver = get_driver(name)
    h_cfg = load_config(get_config_path(home)).harnesses.get(name)
    path, version = detect_harness(driver, h_cfg)
    driver = driver_at_home(driver, h_cfg)
    models, _source = _models(driver, path, version, get_chat_dir(home))
    known = list(dict.fromkeys(level for m in models for level in m.reasoning_levels))
    if known and effort not in known:
        raise ConfigError(
            f"harness '{name}' has no effort '{effort}'. Efforts: {', '.join(known)}."
        )

"""The experiment of ``optimize`` (Spec 12 section 2.4): a YAML file given as ``--config FILE``
on a person's own terminal, or the same keys as text on standard input (``--experiment -``).

Both forms go through one loader and the same key and value checks. The text form also has
limits of its own: a size cap, no anchors or aliases, and no key that names a file.
"""

from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

__all__ = [
    "EXPERIMENT_KEYS",
    "MAX_TEXT_BYTES",
    "is_experiment_file",
    "load_experiment_file",
    "load_experiment_text",
    "refuse_unless_typed",
]

EXPERIMENT_KEYS = (
    "alpha", "source", "data", "profile", "start", "end", "symbols", "objective",
    "min_trades", "test_frac", "test_start", "no_split", "max_combos", "top_k_artifacts",
    "jobs", "grid", "constraint", "backtest", "risk", "instruments", "walk_forward",
)  # fmt: skip
_TEXT = ("alpha", "source", "data", "profile", "objective", "constraint", "start", "end",
         "test_start", "instruments")  # fmt: skip
_WHOLE = ("min_trades", "max_combos", "top_k_artifacts", "jobs")
_SCALAR = (str, int, float, bool)

#: The largest experiment text, in bytes of UTF-8.
MAX_TEXT_BYTES = 65_536
#: The keys that name a file; the text form refuses them.
_FILE_KEYS = ("source", "instruments")


def is_experiment_file(value: str | None) -> bool:
    """``--config`` of ``optimize`` names an experiment file when it is a ``.yaml`` or ``.yml``
    path; JSON, ``@file`` and ``-`` keep their meaning (the backtest config)."""
    return (
        value is not None
        and not value.startswith(("@", "{", "-"))
        and value.lower().endswith((".yaml", ".yml"))
    )


def _plain(value: Any) -> bool:
    """A value JSON can hold: text, numbers, booleans, null, lists and text-keyed mappings."""
    if value is None or isinstance(value, _SCALAR):
        return True
    if isinstance(value, list):
        return all(_plain(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _plain(v) for k, v in value.items())
    return False


def _value_problem(key: str, value: Any) -> str | None:
    """What is wrong with one key of the experiment file, or ``None``. ``null`` is the same as
    leaving the key out. The types are those the matching flag accepts."""
    if value is None:
        return None
    if key in _TEXT:
        return None if isinstance(value, str) else "must be text"
    if key in _WHOLE:
        whole = isinstance(value, int) and not isinstance(value, bool)
        return None if whole else "must be a whole number"
    if key == "test_frac":
        number = isinstance(value, int | float) and not isinstance(value, bool)
        return None if number else "must be a number"
    if key == "no_split":
        return None if isinstance(value, bool) else "must be true or false"
    if key == "symbols":
        listed = isinstance(value, list) and all(isinstance(v, str) for v in value)
        return None if isinstance(value, str) or listed else "must be a list of symbols or text"
    if key == "grid":
        if not isinstance(value, dict):
            return "must be a mapping of parameter names to values"
        for name, values in value.items():
            items = values if isinstance(values, list) else [values]
            if not isinstance(name, str) or not all(isinstance(v, _SCALAR) for v in items):
                return "must map each parameter name to a value, a list of values or a spec"
        return None
    if not isinstance(value, dict) or not _plain(value):
        return "must be a mapping of keys to text, numbers, booleans or lists"
    return None


def refuse_unless_typed(path: str) -> None:
    """Refuse the experiment file ``path`` unless a person typed ``--config path`` on this
    terminal (runner's caller check, as for every file a caller names). The file is not touched
    first, so the error is the same whether it exists or not."""
    from vector_trading.cli import runner

    if runner._typed_local((path,)):
        return
    raise ConfigError(
        "--config: an experiment file is read only on a command a person types on their own "
        "terminal, as --config FILE, and so are the files it names (the experiment key "
        "'instruments' is read only when a person types --config FILE on their own terminal); "
        "the gateway, the server and its jobs, bots, the phone and programs that start vth "
        "cannot name a file here. Give the optimize options as flags and the backtest config "
        "as JSON text."
    )


def _loader(no_aliases: bool) -> Any:
    """The safe YAML loader with dates kept as text; with ``no_aliases`` it refuses anchors and
    aliases before they are composed, so a small text cannot expand into a large value."""
    import yaml

    class TextDates(yaml.SafeLoader):
        def compose_node(self, parent: Any, index: Any) -> Any:
            event = self.peek_event()  # type: ignore[no-untyped-call]
            if no_aliases and (
                isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None)
            ):
                raise ConfigError("--experiment: YAML anchors and aliases are not accepted")
            return super().compose_node(parent, index)

    TextDates.yaml_implicit_resolvers = {
        first: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    return TextDates


def _checked(loaded: Any, label: str, where: str, place: str) -> dict[str, Any]:
    """The loaded experiment after the key and value checks; ``null`` values left out."""
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise ConfigError(f"{label}: the experiment {where} must be a mapping of keys.")
    unknown = sorted(str(k) for k in loaded if k not in EXPERIMENT_KEYS)
    if unknown:
        raise ConfigError(
            f"{label}: the experiment {where} has unknown keys {', '.join(unknown)}. "
            f"Use only {', '.join(EXPERIMENT_KEYS)}."
        )
    for key, value in loaded.items():
        problem = _value_problem(key, value)
        if problem:
            raise ConfigError(f"{label}: '{key}' in {place} {problem}, got {value!r}.")
    return {k: v for k, v in loaded.items() if v is not None}


def load_experiment_file(path: str) -> dict[str, Any]:
    """The experiment file of Spec 12 section 2.4, read with the safe YAML loader. An unquoted
    date or timestamp stays the text written in the file, as the same value given by its flag."""
    import yaml

    try:
        loaded = yaml.load(Path(path).read_text(), Loader=_loader(False))  # noqa: S506 - safe
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"--config: cannot read the experiment file {path}: {exc}") from exc
    return _checked(loaded, "--config", f"file {path}", path)


def load_experiment_text(text: str) -> dict[str, Any]:
    """The experiment given as text on standard input (``--experiment -``): at most
    :data:`MAX_TEXT_BYTES` of UTF-8, no anchors or aliases and no key that names a file, then
    the same key and value checks as the file."""
    import yaml

    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ConfigError("--experiment: the text is larger than 64 KiB")
    try:
        loaded = yaml.load(text, Loader=_loader(True))  # noqa: S506 - a SafeLoader
    except yaml.YAMLError as exc:
        raise ConfigError(f"--experiment: the text is not valid YAML: {exc}") from exc
    if isinstance(loaded, dict):
        for key in _FILE_KEYS:
            if key in loaded:
                raise ConfigError(
                    f"--experiment: the key '{key}' names a file; give an experiment file as "
                    "--config FILE on your own terminal, or the alpha with 'alpha'"
                )
    return _checked(loaded, "--experiment", "text", "the text")

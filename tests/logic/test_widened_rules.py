"""What an update asks for beyond the installed version, and the second yes (Spec 41 sections 16.1 and
16.2): ``WID-R1`` all of it is named, ``WID-R2`` nothing else is, ``WID-R3`` a manifest that cannot be
read counts as no comparison, ``WID-R4`` a chat harness is not installed without the yes. A failure
starts with the rule.

What a rule expects is worked out here from the drawn case, never with the code under test. Nothing is
fetched, built or installed: the step after the stop only says that it was reached.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_readme_store as store
from vector_trading.services.plugin_change_rules import widened
from vector_trading.services.plugin_changes import ChangeService


@contextmanager
def standing_in(module: Any, **functions: Any) -> Iterator[None]:
    """``functions`` in the place of those of ``module``: plain ones, for a mock takes longer to make
    than the case it stands in."""
    held = {name: getattr(module, name) for name in functions}
    for name, function in functions.items():
        setattr(module, name, function)
    try:
        yield
    finally:
        for name, function in held.items():
            setattr(module, name, function)


# --------------------------------------------------------------------------- what a version asks for

# Names that are easily taken for each other: a part of another one, another capital letter.
PROGRAMS = ("demo", "demo-2", "de", "Demo", "other")
VARIABLES = ("DEMO_HOME", "DEMO", "DEMO_HOME_2", "OTHER")
FIELDS = ("model", "mode", "model.name", "Model", "effort")
FOLDERS = (".demo", ".demo2", ".config/demo")
FILES = ("settings.json", "models.json", "settings.toml")
HOSTS = ("a.example", "b.example", "a.example:8443")
KEYS = ("KEY", "KEY_2", "TOKEN")
#: Words on what is sent. Some differ only in white space, which says nothing else.
SENDS = (
    "Nothing.", "Nothing. ", "Your words, to a.example.", "Your  words,\nto a.example.",
    "Your word s, to a.example.", "your words, to a.example.", "",
)  # fmt: skip

#: Where the review names what a version asks for.
LISTS = ("programs", "environment", "reads", "hosts", "permissions", "credentials")


class Update(NamedTuple):
    """The manifests of an installed and of a new version."""

    old: dict[str, Any]
    new: dict[str, Any]


def _some(draw: Drawn, pool: tuple[str, ...], least: int = 0) -> list[str]:
    """Different names of ``pool`` in a drawn order."""
    left, taken = list(pool), []
    for _ in range(draw.randint(least, 3)):
        taken.append(left.pop(draw.randint(0, len(left) - 1)))
    return taken


def _file(draw: Drawn) -> dict[str, Any]:
    return {
        "folder": draw.choice(FOLDERS),
        "file": draw.choice(FILES),
        "fields": _some(draw, FIELDS, 1),
    }


def _harness(draw: Drawn) -> dict[str, Any]:
    table: dict[str, Any] = {"programs": _some(draw, PROGRAMS, 1)}
    if environment := _some(draw, VARIABLES):
        table["environment"] = environment
    if draw.randint(0, 3):
        table["settings"] = _file(draw)
    if draw.randint(0, 1):
        table["models_file"] = _file(draw)
    return {
        "kind": "harness", "hosts": [], "credentials": [], "sends": draw.choice(SENDS),
        "harness": table,
    }  # fmt: skip


def _other(draw: Drawn) -> dict[str, Any]:
    """A manifest of another kind. A page calls its hosts ``connect``."""
    hosts, sends = _some(draw, HOSTS), draw.choice(SENDS)
    if draw.randint(0, 1):
        asked = _some(draw, ("market.read", "market.history", "trade"))
        return {"connect": hosts, "permissions": asked, "sends": sends}
    kind = draw.choice(("connector", "dataset"))
    return {"kind": kind, "hosts": hosts, "credentials": _some(draw, KEYS), "sends": sends}


def _asked(draw: Drawn) -> dict[str, Any]:
    return _harness(draw) if draw.randint(0, 3) else _other(draw)


def _shuffled(draw: Drawn, held: list[str], least: int) -> list[str]:
    """The same names in a drawn order, perhaps without some of them."""
    left, taken = list(held), []
    keep = len(held) if draw.randint(0, 1) else draw.randint(min(least, len(held)), len(held))
    while len(taken) < keep:
        taken.append(left.pop(draw.randint(0, len(left) - 1)))
    return taken


def _no_more(draw: Drawn, old: dict[str, Any]) -> dict[str, Any]:
    """A version that asks for the same as ``old`` or for less, in a drawn order."""
    new = {
        key: _shuffled(draw, held, 0) if isinstance(held, list) else held
        for key, held in old.items()
    }
    if draw.randint(0, 1):
        new["sends"] = f"  {old['sends']}".replace(" ", " \n")
    if "harness" not in old:
        return new
    table = {**old["harness"], "programs": _shuffled(draw, old["harness"]["programs"], 1)}
    if "environment" in table:
        table["environment"] = _shuffled(draw, table["environment"], 0)
    for key in ("settings", "models_file"):
        if key not in table:
            continue
        if draw.randint(0, 3) == 0:
            del table[key]
        else:
            table[key] = {**table[key], "fields": _shuffled(draw, table[key]["fields"], 1)}
    if {"settings", "models_file"} <= set(table) and draw.randint(0, 1):  # which is which
        table["settings"], table["models_file"] = table["models_file"], table["settings"]
    return {**new, "harness": table}


def _update(draw: Drawn) -> Update:
    old = _asked(draw)
    return Update(old, _no_more(draw, old) if draw.randint(0, 3) == 0 else _asked(draw))


def _less(draw: Drawn) -> Update:
    old = _asked(draw)
    return Update(old, _no_more(draw, old))


def asks(manifest: dict[str, Any]) -> set[tuple[str, str]]:
    """All that a version asks for, each as the list it belongs to and the name a person reads."""
    found = {("hosts", name) for key in ("connect", "hosts") for name in manifest.get(key, ())}
    found |= {(key, n) for key in ("permissions", "credentials") for n in manifest.get(key, ())}
    table = manifest.get("harness", {})
    found |= {(key, n) for key in ("programs", "environment") for n in table.get(key, ())}
    for held in (table.get("settings"), table.get("models_file")):
        for field in held["fields"] if held else ():
            found.add(("reads", "~/" + held["folder"] + "/" + held["file"] + ": " + field))
    return found


def other_words(update: Update) -> bool:
    """Whether a harness says something else on what is sent."""
    says = ["\0".join(manifest["sends"].split()) for manifest in update]
    return "harness" in update.new and says[0] != says[1]


def _named(found: dict[str, Any]) -> list[tuple[str, str]]:
    return [(key, name) for key in LISTS for name in found[key]]


#: Cases that always run beside the drawn ones: one harness as it is, and changed in one thing each.
WHOLE: dict[str, Any] = {
    "kind": "harness", "hosts": [], "credentials": [], "sends": "Your words, to a.example.",
    "harness": {
        "programs": ["demo"], "environment": ["DEMO_HOME"],
        "settings": {"folder": ".demo", "file": "settings.json", "fields": ["model"]},
    },
}  # fmt: skip
SPACED = {**WHOLE, "sends": "Your  words,\nto a.example."}
MORE = {**WHOLE, "harness": {**WHOLE["harness"], "programs": ["de", "demo"]}}
SECOND = {**WHOLE["harness"]["settings"], "file": "models.json"}
TWO_FILES = {**WHOLE, "harness": {**WHOLE["harness"], "models_file": SECOND}}


@every(drawn(_update, 96), Update(WHOLE, MORE), Update(WHOLE, TWO_FILES))
def test_wid_r1_all_that_the_new_version_asks_for_in_addition_is_named(update: Update) -> None:
    found = widened(update.old, update.new)
    named = _named(found)
    for one in asks(update.new) - asks(update.old):
        assert named.count(one) == 1, f"WID-R1: {one} is new and named {named.count(one)} times"
    if other_words(update):
        words = {"old": update.old["sends"], "new": update.new["sends"]}
        assert found["sends"] == words, f"WID-R1: other words on what is sent: {found['sends']}"


@every(drawn(_update, 96), Update(WHOLE, SPACED), Update(WHOLE, MORE))
def test_wid_r2_nothing_else_is_named(update: Update) -> None:
    found = widened(update.old, update.new)
    extra = set(_named(found)) - (asks(update.new) - asks(update.old))
    assert not extra, f"WID-R2: {extra} is not new"
    if not other_words(update):
        assert found["sends"] is None, f"WID-R2: the same words: {found['sends']}"
    if "harness" not in update.new:
        assert not found["programs"] + found["environment"] + found["reads"], (
            "WID-R2: only a harness starts, sets and reads"
        )


@every(drawn(_less, 96), Update(WHOLE, SPACED), Update(MORE, WHOLE))
def test_wid_r2_less_and_another_order_never_widen(update: Update) -> None:
    found = widened(update.old, update.new)
    assert not any(found.values()), f"WID-R2: {found} of a version that asks for no more"


# ----------------------------------------------------------- the manifest of the installed version

COMMIT, OTHER = "a" * 40, "b" * 40
PLUGIN = names.Named("kimnt93.demo", "kimnt93", "demo", "harness", False, "kimnt93.demo")
#: What happened to the kept copy; all but the first leave nothing to compare with.
KEPT = (
    "whole", "no file", "empty", "cut", "not text", "no table", "other kind", "other version",
    "other commit", "no copy",
)  # fmt: skip


class Copy(NamedTuple):
    old: dict[str, Any]
    new: dict[str, Any]
    state: str


def _copy(draw: Drawn) -> Copy:
    state = KEPT[0] if draw.randint(0, 2) == 0 else draw.choice(KEPT[1:])
    old = _harness(draw)
    for key in ("settings", "models_file"):  # the manifest wants one folder and two files
        if key in old["harness"]:
            old["harness"][key] = {**old["harness"][key], "folder": ".demo", "file": f"{key}.json"}
    old["sends"] = old["sends"].strip().replace("\n", " ") or "Nothing."
    old["harness"]["programs"] = [name.lower() for name in old["harness"]["programs"]][:1]
    return Copy(old, _harness(draw), state)


def _toml(manifest: dict[str, Any]) -> str:
    """The ``pyproject.toml`` of a harness: a JSON text or list is one of TOML too."""
    lines = ["[tool.vth]", 'kind = "harness"', "contract_revision = 1", "hosts = []"]
    lines.append(f"sends = {json.dumps(manifest['sends'])}")
    tables = [("tool.vth.harness", manifest["harness"])]
    while tables:
        name, table = tables.pop(0)
        lines.append(f"[{name}]")
        for key, held in table.items():
            if isinstance(held, dict):
                tables.append((f"{name}.{key}", held))
            else:
                lines.append(f"{key} = {json.dumps(held)}")
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def copies(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    folder = tmp_path_factory.mktemp("kept")
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


FOLDER: list[Path] = []


@pytest.fixture(autouse=True)
def _folder(copies: Path) -> None:
    FOLDER[:] = [copies]


def _installed(case: Copy) -> dict[str, Any] | None:
    """What the code reads of the installed version 1.0.0 at ``COMMIT`` in this state of its copy."""
    path, text = FOLDER[0] / "pyproject.toml", _toml(case.old)
    written = {
        "empty": b"", "cut": text[: text.index("[tool.vth.harness]") + 9].encode(),
        "not text": b"\xff\xfe" + text.encode(),
        "no table": text[: text.index("[tool.vth.harness]")].encode(),
        "other kind": text.replace('kind = "harness"', 'kind = "connector"').encode(),
    }.get(case.state, text.encode())  # fmt: skip
    if case.state == "no file":
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(written)
    version = "0.9.0" if case.state == "other version" else "1.0.0"
    commit = OTHER if case.state == "other commit" else COMMIT
    kept = store.Kept(PLUGIN, version, FOLDER[0], commit, commit, True)
    found = () if case.state == "no copy" else (kept,)
    with standing_in(store, find=lambda text: found):
        return store.needs_of_installed("kimnt93.demo", {"version": "1.0.0", "commit": COMMIT})


@every(drawn(_copy, 96), *(Copy(WHOLE, MORE, state) for state in KEPT))
def test_wid_r3_a_manifest_that_cannot_be_read_is_never_taken_as_compared(case: Copy) -> None:
    old = _installed(case)
    request = {"action": "update", "allow_yanked": False}
    review = ChangeService._plan(
        SimpleNamespace(_clock=lambda: 0.0), "session", "kimnt93.demo", request,
        kind="harness", from_version="1.0.0", to_version="1.1.0", commit=OTHER, source_url=None,
        manifest=case.new, old=old, line="",
    ).review  # fmt: skip
    if case.state == "whole":
        had = asks(case.old)
        assert review["compared"] is True, "WID-R3: the manifest of the installed version is there"
        assert set(_named(review["widened"])) == asks(case.new) - had, "WID-R1: read from its file"
        return
    assert review["compared"] is False, f"WID-R3: compared with a copy that is: {case.state}"
    assert set(_named(review["widened"])) == asks(case.new), "WID-R3: all is listed"
    words = {"old": None, "new": case.new["sends"]}
    assert review["widened"]["sends"] == words, "WID-R3: the words of the installed one are unknown"


# ------------------------------------------------------------------------------- the second yes


class Change(NamedTuple):
    action: str
    #: The installed version's manifest: ``None`` when nothing is installed.
    old: dict[str, Any] | None
    readable: bool
    new: dict[str, Any]
    accept: bool
    dry_run: bool
    #: Whether the change reads another place than the installed one came from.
    elsewhere: bool


def _change(draw: Drawn) -> Change:
    old = None if draw.randint(0, 7) == 0 else _asked(draw)
    new = _no_more(draw, old) if old is not None and draw.randint(0, 1) else _asked(draw)
    action = "install" if old is None else draw.choice(("install", "update"))
    return Change(
        action, old, draw.randint(0, 5) > 0, new, draw.randint(0, 3) == 0,
        draw.randint(0, 7) == 0, action == "install" and draw.randint(0, 2) == 0,
    )  # fmt: skip


class Reached(Exception):
    """The step after the stop."""


URL = "https://github.com/test/community"


def _kind(manifest: dict[str, Any]) -> str:
    return str(manifest.get("kind", "connector"))


def _spec(manifest: dict[str, Any]) -> pm.PluginSpec:
    kind = pm.MANIFEST_KIND[_kind(manifest)]
    return pm.PluginSpec("kimnt93.demo", kind, pm._group_of(_kind(manifest)), "")


def _nothing(*_args: Any, **_kwargs: Any) -> None:
    """A step before the stop that is not looked at here."""


def _run(case: Change) -> str:
    """How far the change came: ``dry run``, ``stage``, or the words of its refusal."""

    def stage(*_args: Any, **_kwargs: Any) -> None:
        raise Reached

    found = SimpleNamespace(
        version="1.1.0", manifest=SimpleNamespace(kind=_kind(case.new), to_dict=lambda: case.new)
    )
    before = None if case.old is None else {"version": "1.0.0", "commit": COMMIT}
    source = {"kind": "git", "url": f"{URL}-2" if case.elsewhere else URL, "commit": COMMIT}
    old = case.old if case.readable else None
    have = None if case.old is None else _spec(case.old)
    with (
        standing_in(
            pm, _require_git=_nothing, _require_pip=_nothing, _announce=_nothing, _pip=stage,
            _inspect=lambda *_a, **_k: found, _installed_or_none=lambda name: have,
        ),
        standing_in(store, needs_of_installed=lambda name, state: old),
    ):  # fmt: skip
        try:
            result = pm._build(
                case.action, _spec(case.new), before, url=URL, commit=OTHER, path=None,
                dry_run=case.dry_run, installed=None if before is None else source,
                notice=lambda text: None, progress=lambda *step: None, expect_version="1.1.0",
                accept_changes=case.accept,
            )  # fmt: skip
        except Reached:
            return "stage"
        except ConfigError as refused:
            return "\n".join([str(refused), *refused.details["problems"]])
    assert result["status"] == "dry_run", result
    return "dry run"


def _more(case: Change) -> bool:
    """Whether this change over an installed version needs the yes."""
    assert case.old is not None
    if "harness" not in (_kind(case.old), _kind(case.new)):
        return False
    if not case.readable:
        return True
    return bool(asks(case.new) - asks(case.old)) or other_words(Update(case.old, case.new))


@every(
    drawn(_change, 128),
    Change("update", WHOLE, False, WHOLE, False, False, False),
    Change("install", WHOLE, True, MORE, False, False, False),
    Change("install", WHOLE, True, MORE, False, False, True),
    Change("update", WHOLE, True, {**WHOLE, "harness": {"programs": ["de", "other"]}}, False, False,
           False),
    Change("update", WHOLE, True, {"kind": "connector", "hosts": ["a.example"], "credentials": [],
                                   "sends": "Nothing."}, False, False, False),
)  # fmt: skip
def test_wid_r4_a_harness_that_asks_for_more_is_not_installed_without_the_yes(
    case: Change,
) -> None:
    came = _run(case)
    if case.dry_run:
        assert came == "dry run", f"WID-R4: a dry run changes nothing and asks nothing: {came}"
    elif case.old is None or case.accept or not _more(case):
        assert came == "stage", f"WID-R4: refused without need: {came}"
    else:
        assert came not in ("stage", "dry run"), "WID-R4: installed without the yes"
        had = asks(case.old) if case.readable else set()
        for _what, name in asks(case.new) - had:
            assert f": {name}" in came, f"WID-R4: the refusal does not name {name}"
        assert ("--accept-changes" in came) is not case.elsewhere, (
            "WID-R4: the refusal names the update, but not for what an update does not read"
        )

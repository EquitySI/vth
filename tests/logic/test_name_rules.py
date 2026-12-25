"""The rules of plugin names, NAME-R1 to NAME-R4 (Spec 41 section 8.6), on the real functions of
``extensions/names.py``, and NAME-R5 on the services that show the mark; a failure starts with the
rule.

A case is a small catalog and a set of installed plugins of two owners who share four names, so a
name often fits two plugins and is often the present name of one and a former name of another. What
the rules expect is worked out here from the lists, never with the code under test.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

from logic.every import Drawn, drawn, every
from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.extensions.names import Known, Named
from vector_trading.services import dataset_tier, plugin_datasets, plugin_list, plugin_profiles
from vector_trading.services.plugin_sources import lookup

OWNERS = ("equitysi", "kimnt93")
NAMES = ("demo", "old-demo", "new-demo", "feed")
KINDS = ("page", "connector")
TEXTS = (
    *NAMES,
    "vth-src-demo",
    "VTH_src.Demo",
    "nobody",
    *(f"{owner}{mark}{name}" for owner in (*OWNERS, "vth") for mark in "/." for name in NAMES),
)
REFUSED = "refused"


# ------------------------------------------------------------------- what a typed name means


class Typed(NamedTuple):
    text: str
    plugins: tuple[Named, ...]
    lines: tuple[Named, ...]
    installed: bool


def _plugin(draw: Drawn) -> Named:
    owner, name, kind = draw.choice(OWNERS), draw.choice(NAMES), draw.choice(KINDS)
    if kind == "connector" and draw.randint(0, 5) == 0:
        return Named(name, "", name, kind, False, package=name)  # a package without an owner
    package = None
    if kind == "connector":
        package = "vth-src-demo" if (owner, name) == ("equitysi", "demo") else f"{owner}.{name}"
    former = tuple(other for other in NAMES if other != name and draw.randint(0, 3) == 0)
    mark = "." if package else "/"
    official = owner == "equitysi" and draw.randint(0, 2) > 0
    return Named(f"{owner}{mark}{name}", owner, name, kind, official, package, former)


def _several(draw: Drawn, most: int) -> tuple[Named, ...]:
    found: dict[str, Named] = {}
    for _ in range(draw.randint(0, most)):
        plugin = _plugin(draw)
        found.setdefault(plugin.id, plugin)
    return tuple(found.values())


def typed(draw: Drawn) -> Typed:
    lines, installed = _several(draw, 4), draw.choice((False, True))
    if not installed:
        return Typed(draw.choice(TEXTS), lines, lines, False)
    local = {p.id: p for p in (*(p for p in lines if draw.randint(0, 1)), *_several(draw, 2))}
    return Typed(draw.choice(TEXTS), tuple(local.values()), lines, True)


def answer(case: Typed) -> str | None:
    """The id that ``resolve`` chooses, ``refused``, or ``None``."""
    known = Known(case.plugins, case.lines, installed=case.installed)
    try:
        choice = names.resolve(case.text, known, command="remove" if case.installed else "install")
    except ConfigError:
        return REFUSED
    return None if choice is None else choice.plugin.id


def _only(found: set[str]) -> str:
    return found.pop() if len(found) == 1 else REFUSED


def expected(case: Typed) -> str | None:
    """The four steps of Spec 41 section 8.6, each as the set of the plugins that fit it."""
    text = case.text
    if any(p.owner and p.id == text for p in case.plugins):
        return text
    mark = next((mark for mark in "/." if mark in text), None)
    owner, name = text.split(mark, 1) if mark else ("", text)
    if (owner, mark) == ("vth", "/"):
        owner = "equitysi"
    if mark and (fit := {p.id for p in case.plugins if (p.owner, p.name) == (owner, name)}):
        return _only(fit)
    if text.lower().replace("_", "-").replace(".", "-") == "vth-src-demo":
        fit = {p.id for p in case.plugins if p.package == "vth-src-demo"}
        return _only(fit) if fit else None
    if mark:
        fit = {p.id for p in case.plugins if p.owner == owner and name in p.former}
        return _only(fit) if fit else None
    if any(p.owner == "" and p.id == text for p in case.plugins):
        return text
    if fit := {p.id for p in case.plugins if p.name == text}:
        return _only(fit)
    fit = {p.id for p in case.plugins if text in p.former}
    if not fit:
        return None
    if not case.installed or any(line.name == text for line in case.lines):
        return REFUSED
    return _only(fit)


DEMO = Named("equitysi/demo", "equitysi", "demo", "page", True)
THEIRS = Named("kimnt93/demo", "kimnt93", "demo", "page", False)
RENAMED = Named("kimnt93/new-demo", "kimnt93", "new-demo", "page", False, former=("old-demo",))
PRESENT = Named("equitysi/old-demo", "equitysi", "old-demo", "page", True)


@every(
    drawn(typed),
    Typed("demo", (DEMO, THEIRS), (DEMO, THEIRS), False),
    Typed("demo", (THEIRS, DEMO), (THEIRS, DEMO), False),
    Typed("demo", (THEIRS,), (DEMO, THEIRS), True),
)
def test_name_r1_a_name_that_fits_two_plugins_chooses_none(case: Typed) -> None:
    got = answer(case)
    assert got == expected(case), f"NAME-R1: {case} means {expected(case)}, got {got}"
    turned = case._replace(plugins=case.plugins[::-1], lines=case.lines[::-1])
    assert answer(turned) == got, f"NAME-R1: the order of the catalog decides for {case}"
    fit = {p.id for p in case.plugins if p.name == case.text}
    owned = all(p.owner for p in case.plugins)
    if owned and len(fit) > 1:
        assert got == REFUSED, f"NAME-R1: {case.text} fits {sorted(fit)}, got {got}"


@every(
    drawn(typed),
    Typed("old-demo", (RENAMED,), (RENAMED,), False),
    Typed("old-demo", (RENAMED,), (PRESENT, RENAMED), True),
    Typed("old-demo", (RENAMED,), (RENAMED, PRESENT), True),
)
def test_name_r2_a_former_name_chooses_no_code(case: Typed) -> None:
    got = answer(case)
    chosen = next((p for p in case.plugins if p.id == got), None)
    if chosen is None or "/" in case.text or "." in case.text:
        return
    if case.text in (chosen.name, chosen.package):
        return
    assert case.text in chosen.former, f"NAME-R2: {case.text} is no name of {got}"
    assert case.installed, f"NAME-R2: the bare former name {case.text} installs {got}"
    present = [line.id for line in case.lines if line.name == case.text]
    assert not present, f"NAME-R2: {case.text} is {present} and was read as {got}"


# --------------------------------------------------------------------------- what is official

SHIPPED = "https://git.example.test/catalog/list.git"
SCHEMES = ("https://", "http://", "ssh://", "https://user@", "")
HOSTS = ("github.com", "github.com.example.test", "example.test", "GitHub.com", "github.com:443")
LOGINS = ("EquitySI", "equitysi", "EQUITYSI", "equitysi-x", "x-equitysi", "kimnt93", "")
PATHS = ("demo", "demo.git", "demo/", "demo/../../kimnt93/demo", "..", "", "demo?a=b", "demo\n")


class Origin(NamedTuple):
    owner: str
    kind: str | None
    parts: tuple[str, str, str, str]
    shipped: bool = False


def origin(draw: Drawn) -> Origin:
    # the right part is drawn as often as all the wrong ones together
    parts = tuple(
        right[draw.randint(0, len(right) - 1)] if draw.randint(0, 1) else draw.choice(every_one)
        for right, every_one in (
            (SCHEMES[:1], SCHEMES), (HOSTS[:1], HOSTS), (LOGINS[:3], LOGINS), (PATHS[:3], PATHS),
        )
    )  # fmt: skip
    kind = draw.choice(("git", "git", "git", "catalog", "folder", "other", None))
    owner = draw.choice(("equitysi", "equitysi", "kimnt93", ""))
    return Origin(owner, kind, parts, draw.randint(0, 9) == 0)


@every(
    drawn(origin),
    Origin("equitysi", "git", ("https://", "github.com", "equitysi-x", "demo")),
    Origin("equitysi", "git", ("https://", "github.com.example.test", "EquitySI", "demo")),
    Origin("equitysi", "folder", ("https://", "github.com", "EquitySI", "demo")),
)
def test_name_r3_official_is_what_came_from_equitysi(case: Origin) -> None:
    scheme, host, login, path = case.parts
    url = SHIPPED if case.shipped else f"{scheme}{host}/{login}/{path}"
    source = None if case.kind is None else {"kind": case.kind, "url": url}
    here = (scheme, host) == ("https://", "github.com") and login in LOGINS[:3]
    from_equitysi = case.kind == "catalog" or (
        case.kind == "git" and (case.shipped or (here and path in PATHS[:3]))
    )
    want = case.owner == "equitysi" and from_equitysi
    got = names.is_official(case.owner, source, [SHIPPED])
    assert got is want, f"NAME-R3: {case.owner} from {source}: official {got}, want {want}"
    shown = names.display_name("equitysi", "demo", got)
    assert (shown == "demo") is got, f"NAME-R3: {shown} is shown for official {got}"


# ------------------------------------------------------------------------- a former address


class Move(NamedTuple):
    url: tuple[str, str, str, str]
    lines: tuple[Named, ...]


def move(draw: Drawn) -> Move:
    lines = []
    for plugin in _several(draw, 3):
        at = f"https://{draw.choice(HOSTS[:2])}/{draw.choice(LOGINS[:1] + LOGINS[5:6])}"
        lines.append(replace(plugin, repository=f"{at}/{plugin.name}"))
    end = draw.choice(("", ".git", "/"))
    host, login = draw.choice(HOSTS[:3]), draw.choice(LOGINS[:6])
    return Move((host, login, draw.choice((*NAMES, "OLD-demo", "x")), end), tuple(lines))


@every(drawn(move))
def test_name_r4_a_former_address_leads_only_to_its_own_repository(case: Move) -> None:
    host, login, last, end = case.url
    url = f"https://{host}/{login}/{last}{end}"
    here = f"https://{host}/{login}".lower()
    same = [line for line in case.lines if str(line.repository).lower().startswith(f"{here}/")]
    now = any(line.name == last.lower() for line in same)
    want = {str(line.repository) for line in same if last.lower() in line.former}
    got = names.current_address(url, case.lines)
    if now or not want:
        assert got == url, f"NAME-R4: {url} is no former address, got {got}"
    else:
        assert got in want, f"NAME-R4: {url} leads to one of {sorted(want)}, got {got}"


# ------------------------------------------------------------- one mark for a profile or a dataset


class Copy(NamedTuple):
    """An installed profile and an installed dataset of one id, each with what its record says of
    where it came from: ``None`` for an older record, which names nothing."""

    owner: str
    profile: dict[str, Any] | None
    dataset: dict[str, Any] | None


FROM_CATALOG = {"id": "github", "url": "https://github.com/EquitySI/vth-community"}
FOLDER = {"kind": "folder", "path": "/x/EquitySI/demo"}


def _recorded(draw: Drawn) -> dict[str, Any] | None:
    login, path = draw.choice(LOGINS[:6]), draw.choice(PATHS[:3])
    url = f"{SCHEMES[0]}{draw.choice(HOSTS[:3])}/{login}/{path}"
    address = {"kind": "git", "url": url, "folder": "src"}
    return draw.choice((None, FROM_CATALOG, FOLDER, {**FOLDER, "url": url}, address, address))


def copy(draw: Drawn) -> Copy:
    return Copy(draw.choice(("equitysi", "equitysi", "kimnt93")), _recorded(draw), _recorded(draw))


def _official(owner: str, source: dict[str, Any] | None) -> bool:
    if owner != "equitysi" or source is None or "kind" not in source:
        return owner == "equitysi"
    logins = [f"https://github.com/{login}/" for login in LOGINS[:3]]
    return source["kind"] == "git" and source["url"].startswith(tuple(logins))


@contextmanager
def _machine(case: Copy) -> Iterator[None]:
    """A machine that holds the two of ``case`` and no other plugin, and no copy of a catalog."""
    record = {"id": f"{case.owner}/demo", "version": "1.0.0", "commit": None}
    profile = {**record, "market_id": "demo", "file": "demo.yaml", "source": case.profile}
    dataset = {**record, "dataset_id": "demo", "source": case.dataset}
    with ExitStack() as held:
        for module, name, value in (
            (plugin_profiles, "_records", [profile]), (plugin_datasets, "_records", [dataset]),
            (lookup, "_packages", []), (lookup, "_pages", []), (lookup, "lines", ()),
            (plugin_list, "_cached_copy", None),
        ):  # fmt: skip
            held.enter_context(mock.patch.object(module, name, return_value=value))
        yield


@every(
    drawn(copy),
    Copy("equitysi", FOLDER, FOLDER),
    Copy("equitysi", FROM_CATALOG, FOLDER),
    Copy("equitysi", FOLDER, FROM_CATALOG),
    Copy("equitysi", None, None),
)
def test_name_r5_a_copy_has_one_mark_everywhere(case: Copy) -> None:
    item = f"{case.owner}/demo"
    with _machine(case):
        named = {plugin.kind: plugin.official for plugin in lookup.installed()}
        listed = {row["kind"]: row["tier"] == "official" for row in plugin_list._copies()}
        rows = {
            "profile": dataset_tier.profile_fields(Path("demo.yaml")),
            "dataset": dataset_tier.item_fields(dataset_tier.dataset_sources()["demo"]),
        }
        own = dataset_tier.profile_fields(Path("mine.yaml")), dataset_tier.item_fields(None)
    for kind, source in (("profile", case.profile), ("dataset", case.dataset)):
        want, row = _official(case.owner, source), rows[kind]
        got = {
            "a typed name": named[kind],
            "vth plugins list": listed[kind],
            "its row": row["tier"] == "official",
        }
        assert set(got.values()) == {want}, f"NAME-R5: {kind} {item} from {source}: {got}"
        assert (row["owner"], row["plugin"]) == (case.owner, item), f"NAME-R5: {row}"
    for row in own:
        assert row == {"tier": "official", "owner": None, "plugin": None}, f"NAME-R5: {row}"

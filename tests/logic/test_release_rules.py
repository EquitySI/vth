"""The rules of an install from an address, REL-R1 to REL-R6 (Spec 37 section 4.1), on the real
functions of ``services/plugin_sources/releases.py``, and REL-R7, what a catalog with a kind of a
later vth gives (Spec 41 section 15.7); a failure starts with the rule.

A case is what a repository answers to ``git ls-remote``: a few versions, some yanked, some tags of
other folders and other refs between them. What the rules expect is worked out here from the drawn
lists, never with the code under test.
"""

from __future__ import annotations

import json
from typing import NamedTuple

from logic.every import Drawn, drawn, every
from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.catalog import parse_catalog
from vector_trading.services.plugin_sources import releases
from vector_trading.services.plugin_sources.releases import Chosen, Releases

URL = "https://github.com/kimnt93/demo"
#: Lowest first: the order of the versions is written down here, not computed.
ORDER = ("0.9.0", "1.0.0-rc.1", "1.0.0-rc.2", "1.0.0", "1.0.1", "1.0.2", "1.0.10", "2.0.0-a")
COMMITS = tuple(c * 40 for c in "abcdef")
REFUSED = "refused"


class Case(NamedTuple):
    tags: tuple[tuple[str, str], ...]
    yanked: frozenset[str]
    head: str
    installed: str
    at: str
    version: str | None = None
    commit: str | None = None
    allow: bool = False


def _case(draw: Drawn) -> Case:
    tags = tuple((v, draw.choice(COMMITS)) for v in ORDER if draw.randint(0, 1))
    yanked = frozenset(v for v in ORDER if draw.randint(0, 3) == 0)
    installed = draw.choice(ORDER)
    # half of the time the installed commit is the one its tag names
    at = dict(tags).get(installed, COMMITS[0]) if draw.randint(0, 1) else draw.choice(COMMITS)
    asked = draw.randint(0, 3)
    return Case(
        tags,
        yanked,
        draw.choice(COMMITS),
        installed,
        at,
        draw.choice(ORDER) if asked == 1 else None,
        draw.choice(COMMITS) if asked == 2 else None,
        bool(draw.randint(0, 1)),
    )


def _found(case: Case) -> Releases:
    return Releases(case.head, dict(case.tags), case.yanked)


def _install(case: Case) -> Chosen | str:
    try:
        return releases.choose(
            _found(case),
            URL,
            version=case.version,
            commit=case.commit,
            allow_yanked=case.allow,
        )
    except (ConfigError, DataError):
        return REFUSED


def _update(case: Case) -> Chosen | str | None:
    try:
        return releases.choose_update(
            _found(case),
            URL,
            installed=case.installed,
            at=case.at,
            version=case.version,
            commit=case.commit,
            allow_yanked=case.allow,
        )
    except (ConfigError, DataError):
        return REFUSED


def _stable(case: Case) -> list[str]:
    tagged = dict(case.tags)
    return [v for v in ORDER if v in tagged and "-" not in v and v not in case.yanked]


A, B, C = COMMITS[:3]
TWO = (("1.0.0", A), ("1.0.1", B))
PLAIN = Case(TWO, frozenset(), C, "1.0.0", A)


@every(
    drawn(_case),
    PLAIN,
    PLAIN._replace(tags=(*TWO, ("1.0.2", C)), yanked=frozenset({"1.0.2"})),
    PLAIN._replace(tags=(*TWO, ("2.0.0-a", C))),
    PLAIN._replace(tags=(("1.0.2", A), ("1.0.10", B))),
    PLAIN._replace(tags=()),
)
def test_rel_r1_the_highest_release_is_chosen(case: Case) -> None:
    got = _install(case)
    tagged = dict(case.tags)
    if case.commit is not None:
        assert got == REFUSED or got.commit == case.commit, f"REL-R1: {case} took {got}"
    elif case.version is not None:
        if case.version not in tagged:
            assert got == REFUSED, f"REL-R1: {case.version} is no release and gave {got}"
        elif got != REFUSED:
            expected = Chosen(tagged[case.version], case.version, "release")
            assert got == expected, f"REL-R1: {case} took {got}"
    elif stable := _stable(case):
        expected = Chosen(tagged[stable[-1]], stable[-1], "release")
        assert got == expected, f"REL-R1: {case} took {got}, not {expected}"
    else:
        assert got == REFUSED or (got.commit, got.by) == (case.head, "head"), f"REL-R1: {got}"


@every(
    drawn(_case),
    PLAIN._replace(yanked=frozenset({"1.0.1"}), version="1.0.1"),
    PLAIN._replace(yanked=frozenset({"1.0.1"}), version="1.0.1", allow=True),
    PLAIN._replace(yanked=frozenset({"1.0.1"}), commit=B, allow=True),
    PLAIN._replace(tags=(("1.0.1", B),), yanked=frozenset({"1.0.1"}), head=B),
)
def test_rel_r2_a_yanked_release_needs_its_version_and_the_word(case: Case) -> None:
    for got in (_install(case), _update(case)):
        if got is None or got == REFUSED:
            continue
        here = {v for v, commit in case.tags if commit == got.commit}
        if got.by == "release":
            here = {got.version}
        if here and here <= case.yanked:
            named = case.version in here and case.allow
            assert named, f"REL-R2: {case} took {got}, which is yanked"
    if case.version in dict(case.tags) and (case.allow or case.version not in case.yanked):
        assert _install(case) != REFUSED, f"REL-R2: {case} is refused"


# --------------------------------------------------------------------------- what a ref means

FOLDERS = ("", "page/kimnt93/demo", "page/kimnt93/demo2", "demo")


class Refs(NamedTuple):
    folder: str
    #: ``(folder, version, commit, commit an annotated tag stands for, yanked)``
    tags: tuple[tuple[str, str, str, str | None, bool], ...]
    noise: tuple[str, ...]


NOISE = (
    "refs/remotes/origin/HEAD",
    "refs/heads/v1.0.1",
    "refs/remotes/origin/refs/tags/v1.0.1",
    "refs/tags/1.0.1",
    "refs/tags/v1.0",
    "refs/tags/v1.0.1.2",
    "refs/tags/v1.0.1/x",
    "refs/tags/vv1.0.1",
    "refs/tags/x/v1.0.1",
    "refs/tags/yanked/1.0.1",
    "refs/tags/yanked/x/v1.0.1",
    "refs/tags/v1.0.1+build",
)


def _refs(draw: Drawn) -> Refs:
    tags = {}
    for _ in range(draw.randint(0, 6)):
        folder, version, yank = draw.choice(FOLDERS), draw.choice(ORDER), draw.randint(0, 3) == 0
        peeled = draw.choice(COMMITS) if draw.randint(0, 1) else None
        tags[folder, version, yank] = (folder, version, draw.choice(COMMITS), peeled, yank)
    noise = tuple(ref for ref in NOISE if draw.randint(0, 2) == 0)
    return Refs(draw.choice(FOLDERS), tuple(tags.values()), noise)


@every(
    drawn(_refs),
    Refs("", (("", "1.0.0", A, B, False), ("", "1.0.0", C, None, True)), NOISE),
    Refs("demo", (("", "1.0.0", A, None, False), ("page/kimnt93/demo", "1.0.1", B, None, False)), ()),
)  # fmt: skip
def test_rel_r3_only_a_tag_of_this_folder_is_a_release(case: Refs) -> None:
    lines = [f"{C}\tHEAD"]
    for folder, version, commit, peeled, yank in case.tags:
        ref = "refs/tags/" + "/".join(
            filter(None, ("yanked" if yank else "", folder, f"v{version}"))
        )
        lines.append(f"{commit}\t{ref}")
        if peeled is not None:
            lines.append(f"{peeled}\t{ref}^{{}}")
    lines[1:1] = [f"{A}\t{ref}" for ref in case.noise]
    got = releases.parse("\n".join(lines) + "\n", case.folder)
    mine = [tag for tag in case.tags if tag[0] == case.folder]
    expected = {version: peeled or commit for _f, version, commit, peeled, yank in mine if not yank}
    assert got.head == C, f"REL-R3: the head is {got.head}"
    assert dict(got.tags) == expected, f"REL-R3: {case} has {dict(got.tags)}, not {expected}"
    yanked = {version for _f, version, _c, _p, yank in mine if yank}
    assert got.yanked == yanked, f"REL-R3: {case} yanks {set(got.yanked)}, not {yanked}"


# ------------------------------------------------------------------------------------- update


@every(
    drawn(_case),
    PLAIN,
    PLAIN._replace(installed="1.0.1", at=B),
    PLAIN._replace(installed="1.0.1", at=A),
    PLAIN._replace(installed="1.0.1", at=B, version="1.0.0"),
    PLAIN._replace(installed="1.0.2", at=C),
)
def test_rel_r4_an_update_goes_up_unless_a_version_is_named(case: Case) -> None:
    got = _update(case)
    tagged = dict(case.tags)
    if case.version is not None or case.commit is not None:
        if got not in (None, REFUSED):
            wanted = case.commit or tagged[str(case.version)]
            assert got.commit == wanted, f"REL-R4: {case} took {got}"
        return
    higher = [v for v in _stable(case) if ORDER.index(v) > ORDER.index(case.installed)]
    if higher:
        expected = Chosen(tagged[higher[-1]], higher[-1], "release")
        assert got == expected, f"REL-R4: {case} took {got}, not {expected}"
    elif tagged:
        assert got in (None, REFUSED), f"REL-R4: {case} took {got}, nothing is higher"
    else:
        assert got == Chosen(case.head, None, "head"), f"REL-R4: {case} took {got}"


@every(
    drawn(_case),
    PLAIN._replace(installed="1.0.1", at=A),
    PLAIN._replace(installed="1.0.1", at=A, version="1.0.1"),
    PLAIN._replace(installed="1.0.1", at=A, yanked=frozenset({"1.0.1"})),
)
def test_rel_r5_a_moved_release_is_never_taken(case: Case) -> None:
    got = _update(case)
    now = dict(case.tags).get(case.installed)
    if isinstance(got, Chosen) and got.by == "release" and got.version == case.installed:
        assert got.commit == case.at, f"REL-R5: {case} took the moved {case.installed}"
    if got is None:
        assert now in (None, case.at), f"REL-R5: {case} says nothing of the moved release"


# ------------------------------------------------------------------------------ whose plugin

HOSTS = ("https://github.com/", "https://github.com.example.test/", "https://GitHub.com/")
LOGINS = ("EquitySI", "equitysi", "kimnt93", "equitysi-x", "someone")
TOPS = ("page", "dataset", "connector", "plugins", "data", "broker", "tools")
OWNERS = ("equitysi", "kimnt93", "EquitySI", "vth")


class Origin(NamedTuple):
    host: str
    login: str
    folder: str
    typed: str | None
    stated: str | None
    package: bool


def _origin(draw: Drawn) -> Origin:
    package = bool(draw.randint(0, 1))
    host = HOSTS[0] if draw.randint(0, 2) else draw.choice(HOSTS)
    top, owner, name = draw.choice(TOPS), draw.choice(OWNERS), draw.choice(("demo", "other"))
    folder = draw.choice(
        ("", "demo", top, f"{top}/{owner}", f"{top}/{owner}/{name}", f"{top}/{owner}/{name}/1.0.0",
         f"{top}/{owner}.{name}")
    )  # fmt: skip
    typed = draw.choice((None, "demo", "vth/demo", *(f"{o}/demo" for o in OWNERS)))
    stated = f"{draw.choice(OWNERS[:2])}.demo" if package else draw.choice((None, "demo"))
    return Origin(host, draw.choice(LOGINS), folder, typed, stated, package)


@every(
    drawn(_origin),
    Origin(HOSTS[0], "kimnt93", "", "equitysi/demo", "demo", False),
    Origin(HOSTS[0], "EquitySI", "", None, "demo", False),
    Origin(HOSTS[0], "EquitySI", "page/kimnt93/demo", "equitysi/demo", "demo", False),
    Origin(HOSTS[0], "EquitySI", "page/kimnt93/demo", None, "demo", False),
    Origin(HOSTS[0], "EquitySI", "dataset/kimnt93/demo", None, "equitysi.demo", True),
    Origin(HOSTS[0], "EquitySI", "page/kimnt93", None, "demo", False),
    Origin(HOSTS[1], "EquitySI", "", "equitysi/demo", "demo", False),
)
def test_rel_r6_a_name_of_equitysi_comes_from_equitysi(case: Origin) -> None:
    url = f"{case.host}{case.login}/repository"
    try:
        found, _notice = releases.identify(
            url, case.folder, case.typed, case.stated, package=case.package
        )
    except (ConfigError, DataError):
        found = REFUSED
    parts = case.folder.split("/")
    shared = parts[0] in TOPS[:6]
    if len(parts) >= 3 and shared:
        owner: str | None = parts[1]
    elif len(parts) == 2 and parts[0] in ("data", "broker") and "." in parts[1]:
        owner = parts[1].split(".")[0]
    else:
        owner = None
    if found.replace(".", "/").startswith("equitysi/"):
        ours = case.host == HOSTS[0] and case.login.lower() == "equitysi"
        assert ours, f"REL-R6: {url} gave {found}"
        assert not shared or owner == "equitysi", f"REL-R6: {case.folder} of {url} gave {found}"
    if found != REFUSED and owner is not None:
        said = found.replace(".", "/").split("/")[0]
        assert said == owner, f"REL-R6: the folder {case.folder} became {found}"
    own_page = case.login == "kimnt93" and not case.folder and not case.package
    if own_page and case.host == HOSTS[0] and case.typed is None and case.stated:
        assert found == "kimnt93/demo", f"REL-R6: {case} gave {found}"


# ------------------------------------------------------------------------------ a later kind

KNOWN = ("page", "profile", "dataset", "connector", "execution", "harness", "execution-profile")
#: Texts of the form of a kind that this vth does not have, the reserved one too.
LATER = ("x", "execution-profile2", "bot-template", "agent2")
#: What a line of a known kind can have wrong, and what is wrong with a kind itself.
FAULTS = ("commit", "package", "latest", "key", "owner", "name")
NO_KIND = ("js", "source", "X", "", 4, None)


class Listed(NamedTuple):
    """The lines of a catalog by their kind; ``fault`` is ``(line, what is wrong with it)``."""

    kinds: tuple[str, ...]
    fault: tuple[int, object] | None = None


def _listed(draw: Drawn) -> Listed:
    kinds = tuple(
        draw.choice(LATER) if draw.randint(0, 2) == 0 else draw.choice(KNOWN)
        for _ in range(draw.randint(0, 12))
    )
    if not kinds or draw.randint(0, 1):
        return Listed(kinds)
    fault: object = draw.choice(FAULTS) if draw.randint(0, 2) else draw.choice(NO_KIND)
    return Listed(kinds, (draw.randint(0, len(kinds) - 1), fault))


def _row(number: int, kind: str) -> dict[str, object]:
    row: dict[str, object] = {
        "owner": "kimnt93", "name": f"p{number}", "title": "A plugin", "kind": kind,
        "latest": "1.0.0", "versions": [{"version": "1.0.0", "commit": A}],
    }  # fmt: skip
    if kind in ("connector", "execution", "harness"):
        row["package"] = f"kimnt93.p{number}"
    return row


def _spoiled(row: dict[str, object], fault: object) -> dict[str, object]:
    changes: dict[object, dict[str, object]] = {
        "commit": {"versions": [{"version": "1.0.0", "commit": "main"}]},
        "package": {"package": "someone.else"},
        "latest": {"latest": "1.0.1"},
        "key": {"surprise": 1},
        "owner": {"owner": "Not an owner"},
        "name": {"name": "../x"},
    }
    return {**row, **(changes[fault] if fault in FAULTS else {"kind": fault})}


@every(
    drawn(_listed),
    Listed(("connector",) * 49 + ("x", "x")),
    Listed(("x", "connector", "x"), (1, "commit")),
    Listed(("x", "harness"), (1, "commit")),
    Listed(("execution-profile2", "execution-profile"), (1, "commit")),
    Listed(("x", "page"), (0, "commit")),
    Listed(("x", "page"), (0, "js")),
)
def test_rel_r7_only_a_line_of_an_unknown_kind_is_left_out(case: Listed) -> None:
    rows = [_row(number, kind) for number, kind in enumerate(case.kinds)]
    refuses = False
    if case.fault is not None:
        number, fault = case.fault
        rows[number] = _spoiled(rows[number], fault)
        # Nobody here can judge a line of a later kind: only its kind is read.
        refuses = fault not in FAULTS or case.kinds[number] in KNOWN
    text = json.dumps(
        {"schema": "vth.plugin.catalog.v4", "revision": 1,
         "generated_at": "2026-12-31T00:00:00Z", "entries": rows}
    )  # fmt: skip
    try:
        catalog = parse_catalog(text, source_id="github", revision=C)
        said = ""
    except ConfigError as error:
        said = str(error)
    assert bool(said) == refuses, f"REL-R7: {case}: {said or 'it is read'}"
    if said:
        return
    want = [f"kimnt93/p{n}" for n, kind in enumerate(case.kinds) if kind in KNOWN]
    assert [entry.display for entry in catalog.plugins] == want, f"REL-R7: {case}"
    assert catalog.left_out == len(rows) - len(want), f"REL-R7: {case}: {catalog.left_out}"

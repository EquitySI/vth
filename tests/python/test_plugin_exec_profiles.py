"""An execution profile as a plugin (Spec 44 section 7): installed from the catalog, an address or a
local folder, updated beside the versions that are here, pinned, and removed with the names of what
uses it. The machines are those of ``test_plugin_release_install`` and ``test_plugin_address``: real
git on local repositories, a fake raw host that records what it is asked, no network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_exec_profile_file import FUTURES
from test_plugin_address import Machine, Plugin, _ok, _write, machine  # noqa: F401
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_release_install import (  # noqa: F401
    Community,
    Shape,
    _review,
    _vth,
    community,
    page,
)
from test_plugin_ui_session import APPLY, UI, Page, pair, post
from test_plugin_versions_python import world  # noqa: F401

from vector_trading.services import plugin_exec_profiles
from vector_trading.services.execution.profiles import store
from vector_trading.services.plugin_sources import removal

ID = "equitysi/futures-even"


def written(version: str, folder: str) -> dict[str, str]:
    """The file of ``version``; its pace is ``6<last digit>s``, so each version has its own."""
    text = FUTURES.replace("version: 1.0.0", f"version: {version}")
    text = text.replace("pace: 1m", f"pace: 6{version[-1]}s")
    return {f"{folder}/execution-profile.yaml": text}


SHAPE = Shape(
    "execution-profile", "execution-profile", "futures-even", ID, "execution-profile", written
)
OWN = Plugin(
    "execution-profile", "futures-even", "kimnt93/futures-even", "execution profile", written
)

#: The commit of each version, by the repository it is in.
MADE: dict[str, dict[str, str]] = {}


def release(community: Community, *versions: str) -> list[dict[str, Any]]:  # noqa: F811
    """Each version at a commit of its own, and the rows of the catalog."""
    mine = MADE.setdefault(str(community.repo), {})
    for version in versions:
        if version not in mine:
            mine[version] = community.commit(written(version, f"{SHAPE.prefix}/src"))
    return [{"version": v, "commit": mine[v]} for v in versions]


def publish(community: Community, *versions: str, **yanked: bool) -> None:  # noqa: F811
    rows = release(community, *versions)
    if yanked:
        rows[0]["yanked"] = True
    community.publish((SHAPE, rows), schema="v4")


def folder(community: Community) -> Path:  # noqa: F811
    return Path(community.settings.home) / "execution-profiles" / "equitysi" / "futures-even"


def held(community: Community) -> dict[str, bytes]:  # noqa: F811
    return {path.name: path.read_bytes() for path in sorted(folder(community).glob("*.*"))}


def pace(community: Community, version: str) -> str:  # noqa: F811
    profile = store.load(community.settings, "equitysi", "futures-even", version)[1]
    return str(profile.values["timing"]["pace"])


# ------------------------------------------------------------------------------- the catalog


def test_an_install_stores_the_file_of_the_release_at_its_commit(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0")
    code, doc, said = _vth("install", ID)
    assert code == 0, said
    assert (doc["data"]["name"], doc["data"]["after"]["version"]) == (ID, "1.0.0")
    assert f"vth exec profiles show {ID}@1.0.0" in said and not doc["data"]["restart_required"]
    record = store.stored(community.settings, "equitysi", "futures-even", "1.0.0")
    assert record is not None
    assert record.commit == release(community, "1.0.0")[0]["commit"]
    assert record.source == {"id": community.source.id, "url": community.source.url}
    assert record.path.read_text() == written("1.0.0", "x")["x/execution-profile.yaml"]
    assert _vth("install", ID)[1]["data"]["status"] == "unchanged"


def test_an_update_adds_a_version_and_an_old_one_installs_beside(community: Community) -> None:  # noqa: F811
    """EXP-R11: 1.1.0 is installed beside 1.0.0, and 1.0.0 stays as it was stored."""
    publish(community, "1.0.0")
    assert _vth("install", ID)[0] == 0
    first = held(community)
    publish(community, "1.0.0", "1.0.5", "1.1.2")
    code, doc, said = _vth("update", ID)
    assert code == 0, said
    assert doc["data"]["after"]["version"] == "1.1.2" and "beside 1.0.0" in said
    assert _vth("install", ID, "--version", "1.0.5")[0] == 0
    assert first.items() <= held(community).items()
    assert [pace(community, v) for v in ("1.0.0", "1.0.5", "1.1.2")] == ["60s", "65s", "62s"]
    assert store.versions(community.settings, "equitysi", "futures-even") == [
        "1.1.2", "1.0.5", "1.0.0",
    ]  # fmt: skip


def test_a_pinned_one_is_updated_only_by_its_version(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0")
    assert _vth("install", ID)[0] == 0
    assert _vth("pin", ID)[0] == 0
    publish(community, "1.0.0", "1.1.2")
    before = held(community)
    code, _doc, said = _vth("update", ID)
    assert code != 0 and "is pinned" in said
    assert held(community) == before
    assert _vth("update", ID, "--version", "1.1.2")[0] == 0
    assert store.pinned(community.settings, "equitysi", "futures-even") == "1.1.2"
    code, doc, said = _vth("update", ID, "--version", "1.0.0")  # stored already: only the pin goes
    assert (code, doc["data"]["status"]) == (0, "changed") and "the pin moves to 1.0.0" in said
    assert store.pinned(community.settings, "equitysi", "futures-even") == "1.0.0"
    assert before.items() <= held(community).items()
    assert _vth("unpin", ID)[0] == 0
    assert store.current(community.settings, "equitysi", "futures-even") == "1.1.2"


def test_a_yanked_version_installs_only_with_allow_yanked(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0", "1.1.2", yanked=True)
    code, _doc, said = _vth("install", ID, "--version", "1.0.0")
    assert code != 0 and "is yanked" in said and not folder(community).exists()
    assert _vth("install", ID, "--version", "1.0.0", "--allow-yanked")[0] == 0
    assert list(held(community)) == ["1.0.0.json", "1.0.0.yaml"]


def test_a_dry_run_shows_the_file_and_stores_nothing(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0")
    code, doc, said = _vth("install", ID, "--dry-run")
    assert code == 0, said
    assert "at_end: last-order" in json.dumps(doc["data"]) and not folder(community).exists()


BROKEN = {
    "a missing field": ("  at_end: last-order\n", "", "timing.at_end"),
    "a contradiction": ("after: 14m", "after: 10m", "timing.latest_end.after"),
    "another version": ("version: 1.0.2", "version: 1.0.3", "states 1.0.3"),
    "another name": ("id: futures-even", "id: thin-market", "thin-market"),
    "too large": ("schema:", "#" * 128_000 + "\nschema:", "128000 bytes"),
}


@pytest.mark.parametrize("case", BROKEN)
def test_a_file_that_breaks_a_rule_changes_nothing(community: Community, case: str) -> None:  # noqa: F811
    """EXP-R1: it is refused when it is installed, and the version before it stays."""
    publish(community, "1.0.0")
    assert _vth("install", ID)[0] == 0
    before = held(community)
    old, new, said_of = BROKEN[case]
    ((name, text),) = written("1.0.2", f"{SHAPE.prefix}/src").items()
    assert old in text
    commit = community.commit({name: text.replace(old, new, 1)})
    rows = [*release(community, "1.0.0"), {"version": "1.0.2", "commit": commit}]
    community.publish((SHAPE, rows), schema="v4")
    code, _doc, said = _vth("update", ID)
    assert code != 0 and said_of in " ".join(said.split()), said
    assert held(community) == before


def test_a_version_published_again_with_other_content_is_refused(community: Community) -> None:  # noqa: F811
    """EXP-R11: 1.0.0 with another pace takes no place, from any way in."""
    publish(community, "1.0.0")
    assert _vth("install", ID)[0] == 0
    before = held(community)
    ((name, text),) = written("1.0.0", f"{SHAPE.prefix}/src").items()
    moved = community.commit({name: text.replace("pace: 60s", "pace: 2m")})
    community.publish((SHAPE, [{"version": "1.0.0", "commit": moved}]), schema="v4")
    for command in (("install", ID), ("update", ID), ("install", ID, "--version", "1.0.0")):
        code, _doc, said = _vth(*command)
        assert code != 0 and "a stored version never changes" in " ".join(said.split()), said
        assert held(community) == before


# ------------------------------------------------------------------------------- the removal


def test_a_removal_names_what_uses_it_and_takes_every_version(
    community: Community,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The choice of an account comes with a later package; here two uses are planted."""
    publish(community, "1.0.0", "1.1.2")
    for version in ("1.0.0", "1.1.2"):
        assert _vth("install", ID, "--version", version)[0] == 0
    planted = (store.Use("account", "paper-1", "1.0.0"), store.Use("strategy", "even", "1.1.2"))
    settings = community.settings
    assert removal.stops_of_removal(settings, "execution-profile", ID) == [], "nothing follows it"
    monkeypatch.setattr(store, "uses", lambda *_args: planted)
    assert removal.stops_of_removal(settings, "execution-profile", ID) == [
        {"kind": "account", "name": "paper-1 (uses 1.0.0)"},
        {"kind": "strategy", "name": "even (uses 1.1.2)"},
    ], "the review of the page has words for these two kinds"
    code, _doc, said = _vth("remove", ID)
    assert code != 0 and "paper-1 (uses 1.0.0)" in said, "without --yes it only says what uses it"
    assert f"These use {ID} and their next order is refused without it:" in said
    assert "credentials" not in said and len(held(community)) == 4
    code, _doc, said = _vth("remove", ID, "--yes")
    assert code == 0, said
    said = " ".join(said.split())
    assert f"the account paper-1 uses {ID}@1.0.0: its next order is refused" in said
    assert f"the strategy even uses {ID}@1.1.2: its next order is refused" in said
    assert not folder(community).exists()
    assert _vth("remove", ID)[1]["data"]["status"] == "unchanged"


def test_a_removal_without_uses_names_none(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0")
    assert _vth("install", ID)[0] == 0
    code, _doc, said = _vth("remove", ID)
    assert code == 0 and "next order" not in said


# ------------------------------------------------------------------------------- list and click


def test_the_list_shows_the_version_the_plugin_is_at(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0", "1.1.2")
    for version in ("1.1.2", "1.0.0"):
        assert _vth("install", ID, "--version", version)[0] == 0
    rows = [row for row in _vth("list")[1]["data"]["items"] if row["name"] == ID]
    assert [(row["kind"], row["version"]) for row in rows] == [("execution-profile", "1.1.2")]
    rows = [row for row in _vth("catalog")[1]["data"]["entries"] if row["id"] == ID]
    assert len(rows) == 1 and rows[0]["installed"]
    assert "rules" not in json.dumps(rows) and "at_end" not in json.dumps(rows)


def test_a_click_installs_the_version_that_was_reviewed(community: Community, page: Page) -> None:  # noqa: F811
    publish(community, "1.0.0")
    with page.client() as ui:
        pair(ui, page.terminal)
        confirm = _review(ui, SHAPE)["confirm_id"]
        assert not folder(community).exists(), "a review stores nothing"
        answer = post(ui, APPLY, {"confirm_id": confirm})
        assert answer.status_code == 200, answer.text
        job = ui.get(f"/api/v1/plugins/changes/jobs/{answer.json()['job_id']}", headers=UI).json()
    assert (job["state"], job["error"]) == ("succeeded", None), job
    assert pace(community, "1.0.0") == "60s"


# ------------------------------------------------------------------------------- without a catalog


def _own(machine: Machine, version: str) -> str:  # noqa: F811
    return str(
        store.load(machine.settings, "kimnt93", "futures-even", version)[1].values["timing"]["pace"]
    )


def test_an_address_installs_updates_and_keeps_every_version(machine: Machine) -> None:  # noqa: F811
    commits = machine.released(OWN)
    done, said = _ok("install", "--url", OWN.url, "--version", "1.0.0")
    assert (done["after"], "kind: execution-profile" in said) == (
        {"version": "1.0.0", "commit": commits["1.0.0"]}, True,
    )  # fmt: skip
    assert _ok("update", OWN.id)[0]["after"]["version"] == "1.0.1"
    assert [_own(machine, version) for version in ("1.0.0", "1.0.1")] == ["60s", "61s"]
    assert store.versions(machine.settings, "kimnt93", "futures-even") == ["1.0.1", "1.0.0"]


def test_a_local_folder_installs_and_a_changed_file_of_a_version_is_refused(
    machine: Machine,  # noqa: F811
    tmp_path: Path,
) -> None:
    work = _write(tmp_path / "work", OWN.source("1.0.1"))
    assert _ok("install", OWN.typed, "--path", str(work))[0]["after"]["version"] == "1.0.1"
    _write(work, {k: v.replace("61s", "2m") for k, v in OWN.source("1.0.1").items()})
    code, _doc, said = _vth("install", OWN.typed, "--path", str(work))
    assert code == 1 and "a stored version never changes" in " ".join(said.split())
    assert _own(machine, "1.0.1") == "61s"
    _write(work, OWN.source("1.0.2"))
    assert _ok("update", OWN.id)[0]["after"]["version"] == "1.0.2"
    assert store.versions(machine.settings, "kimnt93", "futures-even") == ["1.0.2", "1.0.1"]


def test_no_plugin_takes_the_owner_of_the_own_profiles(machine: Machine, tmp_path: Path) -> None:  # noqa: F811
    work = _write(tmp_path / "work", OWN.source("1.0.1"))
    code, _doc, said = _vth("install", "local/futures-even", "--path", str(work))
    assert code == 1, said
    assert not store.root(machine.settings).exists()
    for name in ("local/futures-even", "../x", "futures-even"):
        assert plugin_exec_profiles.record_of(name) is None
        assert plugin_exec_profiles.facts_at(name, "1.0.1") is None

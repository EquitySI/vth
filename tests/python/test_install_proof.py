"""The proof that a connector class is the one its package ships (Spec 33 section 14.11).

Every package here is a folder in the layout pip leaves, with a real ``RECORD`` and
``direct_url.json``. Nothing is installed and no request is made.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from order_double import COMMIT, REPOSITORY, InstalledPackage, listed, no_sockets

from vector_trading.connectors import install_proof
from vector_trading.services import plugin_packages

NAME = "equitysi.dnse-sandbox"


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    no_sockets(monkeypatch)
    monkeypatch.setattr(install_proof, "BUNDLE_FILE", tmp_path / "bundled_plugins.json")


@pytest.fixture
def package(tmp_path: Path) -> InstalledPackage:
    return InstalledPackage(tmp_path / "site")


def test_an_official_package_with_all_its_files_is_proved(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert len(package.files) == 12
    cls = package.load(monkeypatch)
    assert install_proof.problem(cls, NAME, listed) is None
    # The name is compared in its normalized form.
    assert install_proof.problem(cls, "Equitysi-Dnse_Sandbox", listed) is None


@pytest.mark.parametrize(
    ("document", "why"),
    [
        ({"url": "file:///work/plugin", "dir_info": {"editable": True}}, "official plugin"),
        ({"url": "file:///work/plugin", "dir_info": {}}, "official plugin"),
        ({"url": "https://example.com/x.whl", "archive_info": {}}, "official plugin"),
        (
            {
                "url": "https://github.com/someone/vth-community",
                "vcs_info": {"vcs": "git", "commit_id": COMMIT},
            },
            "official plugin",
        ),
        ({"url": REPOSITORY, "vcs_info": {"vcs": "hg", "commit_id": COMMIT}}, "official plugin"),
        ({"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": "main"}}, "no commit"),
        ({"url": REPOSITORY, "vcs_info": {"vcs": "git"}}, "no commit"),
        ({"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": "0" * 40}}, "does not list"),
        ({}, "official plugin"),
    ],
)
def test_another_source_or_a_commit_that_is_not_listed_is_not_proved(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch, document: dict[str, Any], why: str
) -> None:
    package.source(document)
    problem = install_proof.problem(package.load(monkeypatch), NAME, listed)
    assert problem is not None and why in problem


def test_the_folder_of_the_commit_is_the_one_the_catalog_lists(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = {"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
    package.source({**source, "subdirectory": "connector/equitysi/dnse-sandbox"})
    cls = package.load(monkeypatch)
    right = {COMMIT: "connector/equitysi/dnse-sandbox"}
    assert install_proof.problem(cls, NAME, lambda _: right) is None
    other = install_proof.problem(cls, NAME, lambda _: {COMMIT: "connector/equitysi/okx-sandbox"})
    assert other is not None and "another folder" in other


def test_the_official_repository_is_the_one_of_the_shipped_list() -> None:
    assert install_proof.official_repositories() == {REPOSITORY}


def _edit(package: InstalledPackage) -> None:
    (package.folder / "part_3.py").write_text("N = 30\n", encoding="utf-8")


def _delete(package: InstalledPackage) -> None:
    (package.folder / "part_3.py").unlink()


def _add(package: InstalledPackage) -> None:
    (package.folder / "part_9.py").write_text("N = 9\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (_edit, "part_3.py is not the one that was installed"),
        (_delete, "part_3.py cannot be read"),
        (_add, "part_9.py beside its modules"),
    ],
    ids=["edited", "missing", "added"],
)
def test_eleven_of_twelve_files_or_one_more_is_not_proved(
    package: InstalledPackage,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[InstalledPackage], None],
    why: str,
) -> None:
    cls = package.load(monkeypatch)
    assert install_proof.problem(cls, NAME, listed) is None
    change(package)
    problem = install_proof.problem(cls, NAME, listed)
    assert problem is not None and why in problem


@pytest.mark.parametrize("kind", ["no-hash", "md5", "twice", "empty", "gone"])
def test_a_record_that_states_no_hash_proves_nothing(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    record = package.info / "RECORD"
    lines = record.read_text(encoding="utf-8").splitlines()
    at = next(n for n, line in enumerate(lines) if "part_3.py" in line)
    if kind == "no-hash":
        lines[at] = f"{package.module}/part_3.py,,"
    elif kind == "md5":
        lines[at] = f"{package.module}/part_3.py,md5=abc,7"
    elif kind == "twice":
        lines.append(lines[at])
    record.write_text("" if kind == "empty" else "\n".join(lines) + "\n", encoding="utf-8")
    if kind == "gone":
        record.unlink()
    problem = install_proof.problem(package.load(monkeypatch), NAME, listed)
    assert problem is not None and "RECORD" in problem


def test_byte_code_the_installer_compiled_needs_no_hash(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (package.info / "RECORD").open("a", encoding="utf-8") as handle:
        handle.write(f"{package.module}/__pycache__/part_3.cpython-314.pyc,,\n")
    assert install_proof.problem(package.load(monkeypatch), NAME, listed) is None


def test_a_package_replaced_after_its_class_was_loaded_is_not_proved(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    cls = package.load(monkeypatch)
    _edit(package)
    package.record()  # another build, whole in itself
    problem = install_proof.problem(cls, NAME, listed)
    assert problem is not None and "start it again" in problem


def test_a_class_is_judged_by_the_package_whose_entry_point_gave_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = InstalledPackage(tmp_path / "site", name="someone.dnse-sandbox")
    problem = install_proof.problem(other.load(monkeypatch), NAME, listed)
    assert problem == "it comes from the package 'someone.dnse-sandbox'"
    alone = type("Alone", (), {})
    assert install_proof.problem(alone, NAME, listed) == (
        "it was not loaded from an installed package"
    )


def test_a_class_built_outside_the_files_of_the_package_is_not_proved(
    package: InstalledPackage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "outside_base.py").write_text("class Extra:\n    pass\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(outside))
    code = package.folder / "__init__.py"
    text = code.read_text(encoding="utf-8").replace("Packaged(", "Packaged(Extra, ")
    code.write_text(f"from outside_base import Extra\n{text}", encoding="utf-8")
    package.record()
    problem = install_proof.problem(package.load(monkeypatch), NAME, listed)
    assert problem == "its class Extra is not in a file of the package"


def test_a_package_on_the_path_twice_in_two_folders_is_not_proved(
    package: InstalledPackage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cls = package.load(monkeypatch)
    monkeypatch.syspath_prepend(str(package.site))
    assert install_proof.problem(cls, NAME, listed) is None
    second = InstalledPackage(tmp_path / "second")
    monkeypatch.syspath_prepend(str(second.site))
    assert install_proof.problem(cls, NAME, listed) == "the package is installed 2 times"


# ------------------------------------------------------------------------------- the bundle record


def _bundle(installed: InstalledPackage, **changes: Any) -> None:
    line = {
        "package": installed.name,
        "version": "1.0.0",
        "commit": COMMIT,
        "files": [
            {
                "name": path.relative_to(installed.site).as_posix(),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for path in installed.files
        ],
    }
    install_proof.BUNDLE_FILE.write_text(json.dumps([{**line, **changes}]), encoding="utf-8")


def _bundle_problem(package: InstalledPackage, monkeypatch: pytest.MonkeyPatch) -> str | None:
    return install_proof.problem(package.load(monkeypatch), NAME, lambda _: {})


def test_a_bundled_package_needs_no_catalog(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    package.source({"url": "file:///image/wheels/x.whl", "archive_info": {}})
    assert _bundle_problem(package, monkeypatch) is not None  # the record is missing: empty
    _bundle(package)
    assert install_proof.problem(package.load(monkeypatch), NAME, lambda _: {}) is None


@pytest.mark.parametrize(
    "changes",
    [{"version": "1.0.1"}, {"package": "equitysi.okx-sandbox"}, {"files": []}, {"files": "x"}],
)
def test_a_bundle_line_for_something_else_proves_nothing(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    package.source({"url": "file:///image/wheels/x.whl", "archive_info": {}})
    _bundle(package, **changes)
    problem = _bundle_problem(package, monkeypatch)
    assert problem is not None and "official plugin repository" in problem


def test_a_bundle_line_names_every_module_with_its_hash(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    package.source({"url": "file:///image/wheels/x.whl", "archive_info": {}})
    _bundle(package)
    whole = json.loads(install_proof.BUNDLE_FILE.read_text(encoding="utf-8"))
    for change in ("drop", "other"):
        files = [dict(item) for item in whole[0]["files"]]
        at = next(n for n, item in enumerate(files) if item["name"].endswith("part_3.py"))
        if change == "drop":
            del files[at]
        else:
            files[at]["sha256"] = "0" * 64
        _bundle(package, files=files)
        assert _bundle_problem(package, monkeypatch) is not None, change


def test_a_missing_or_unreadable_bundle_record_is_an_empty_one(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    assert install_proof.bundled(path) == ()
    for text in ("not json", "{}", '[{"package": "x"}]', "[1]", "null"):
        path.write_text(text, encoding="utf-8")
        assert install_proof.bundled(path) == (), text


def test_the_core_ships_a_bundle_record() -> None:
    shipped = Path(install_proof.__file__).resolve().parents[1] / "bundled_plugins.json"
    assert isinstance(json.loads(shipped.read_text(encoding="utf-8")), list)


# ---------------------------------------------------------------------------- the catalog's copy


def test_the_commits_come_from_the_catalog_copy_on_this_machine(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    cls = package.load(monkeypatch)
    asked: list[str] = []
    entry: Any = None

    def cached_entry(name: str) -> Any:
        asked.append(name)
        return entry

    monkeypatch.setattr(plugin_packages, "cached_entry", cached_entry)
    missing = install_proof.problem(cls, NAME)
    assert missing is not None and "does not list" in missing
    version = SimpleNamespace(commit=COMMIT, folder=None)
    entry = SimpleNamespace(name=NAME, folder=None, versions=(version,))
    assert install_proof.problem(cls, NAME) is None
    entry = SimpleNamespace(name="equitysi.okx-sandbox", folder=None, versions=(version,))
    assert install_proof.problem(cls, NAME) is not None
    assert set(asked) == {NAME}


def test_a_catalog_copy_that_cannot_be_read_proves_nothing(
    package: InstalledPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(name: str) -> Any:
        raise OSError("disk")

    problem = install_proof.problem(package.load(monkeypatch), NAME, broken)
    assert problem == "its install cannot be read (OSError)"

"""An execution package is linted on its own distribution's files only (Spec 35 section 12).

Each test installs small packages as pip leaves them (the files, a dist-info and its ``RECORD``)
into a folder on ``sys.path`` and runs the real discovery. Packages share the ``vth`` namespace
(Spec 37, CCR-37-14); nothing here touches a network.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from vector_trading.services.execution import (
    ExecutionPluginError,
    discover_algos,
    get_algo,
    plugins,
)

ALGO = "vth/community_ann/slicer"
OTHER = "vth/community_bob/venue"

ALGO_SOURCE = """\
from vector_trading.services.execution import EXEC_CONTRACT_REVISION, Finish


class Slicer:
    name = "ann-slicer"
    version = "1.0.0"
    options_schema = {}
    contract_revision = EXEC_CONTRACT_REVISION

    def validate(self, parent, constraints):
        return None

    def plan(self, parent, constraints):
        return ()

    def decide(self, snapshot, state):
        return Finish("plan-complete")
"""
CONNECTOR_SOURCE = "from vector_trading.connectors.fake import FakeConnector\n"


class Site:
    """A folder of installed packages, first on ``sys.path``."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def write(self, name: str, text: str) -> None:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def install(
        self,
        name: str,
        files: dict[str, str],
        entry: str = "",
        *,
        record: list[str] | None = None,
    ) -> None:
        """Write ``files`` and a dist-info whose ``RECORD`` lists them, or lists ``record``."""
        info = f"{name}-1.0.0.dist-info"
        meta = {
            f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n",
            f"{info}/entry_points.txt": entry,
        }
        for path, text in {**files, **meta}.items():
            self.write(path, text)
        rows = [*(files if record is None else record), *meta]
        self.write(f"{info}/RECORD", "".join(f"{row},,\n" for row in rows))
        importlib.invalidate_caches()

    def algo(
        self,
        files: dict[str, str] | None = None,
        *,
        source: str = ALGO_SOURCE,
        record: list[str] | None = None,
    ) -> None:
        """The execution package ``ann.slicer``, with ``files`` beside its ``__init__.py``."""
        self.install(
            "ann.slicer",
            {f"{ALGO}/__init__.py": source, **(files or {})},
            "[vector_trading.execution]\nslicer = vth.community_ann.slicer:Slicer\n",
            record=record,
        )

    def connector(self, slug: str = "venue") -> None:
        """The connector package ``bob.<slug>``."""
        self.install(
            f"bob.{slug}",
            {f"vth/community_bob/{slug}/__init__.py": CONNECTOR_SOURCE},
            f"[vector_trading.connectors]\n{slug} = vth.community_bob.{slug}:FakeConnector\n",
        )


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.setattr(plugins, "_packages", {})
    yield Site(folder)
    for name in [name for name in sys.modules if name.partition(".")[0] in {"vth", "ann_lib"}]:
        del sys.modules[name]


def refused() -> str:
    """The message of the lint refusal, after a check that none of the package ran."""
    assert "ann-slicer" not in discover_algos()
    with pytest.raises(ExecutionPluginError) as caught:
        get_algo("ann-slicer")
    assert caught.value.details == {"package": "ann.slicer", "reason": "lint"}
    assert "vth.community_ann.slicer" not in sys.modules
    return str(caught.value)


# ---------------------------------------------------------------------- side by side


@pytest.mark.parametrize(
    "order",
    [("algo", "venue"), ("venue", "algo"), ("dnse", "algo", "venue"), ("dnse", "venue", "algo")],
    ids="-".join,
)
def test_an_execution_package_works_beside_connectors_in_any_install_order(
    site: Site, order: tuple[str, ...]
) -> None:
    for item in order:
        if item == "algo":
            site.algo()
        else:
            site.connector(item)
    assert list(discover_algos()) == ["ann-slicer"]
    assert plugins.algo_package("ann-slicer") == "ann.slicer"
    assert "vth.community_bob" not in sys.modules


def test_a_package_reaches_its_own_files_in_every_form(site: Site) -> None:
    source = (
        "import vth.community_ann.slicer.sizes\n"
        "import vth.community_ann.slicer.sizes as sizes_too\n"
        "from vth.community_ann import slicer\n"
        "from vth.community_ann.slicer import sizes\n"
        "from vth.community_ann.slicer.sizes import *\n"
        "from . import sizes as again\n"
        "from .deep.more import DEPTH\n"
        "from .plain import leaf\n"
        "try:\n    from ._fast import split\nexcept ImportError:\n    split = None\n"
        "def half():\n    return vth.community_ann.slicer.sizes.HALF\n"
    )
    site.connector()
    site.algo(
        {
            f"{ALGO}/sizes.py": "HALF = 2\n",
            f"{ALGO}/plain/leaf.py": "",
            f"{ALGO}/deep/__init__.py": "",
            f"{ALGO}/deep/more.py": "from ..sizes import HALF as DEPTH\n",
        },
        source=source + ALGO_SOURCE,
    )
    assert list(discover_algos()) == ["ann-slicer"]


def test_a_broken_package_is_named_when_a_good_one_shares_the_namespace(site: Site) -> None:
    site.install(
        "zed.good",
        {"vth/community_zed/good/__init__.py": ALGO_SOURCE.replace("ann-slicer", "zed-good")},
        "[vector_trading.execution]\ngood = vth.community_zed.good:Slicer\n",
    )
    assert list(discover_algos()) == ["zed-good"]
    site.algo({f"{ALGO}/net.py": "import socket\n"})
    assert "imports socket" in refused()
    assert list(discover_algos()) == ["zed-good"]


# ---------------------------------------------------------------------- its own files


@pytest.mark.parametrize(
    "source",
    ["from vector_trading.connectors.fake import FakeConnector\n", "import httpx\n"],
    ids=["connector", "network"],
)
@pytest.mark.parametrize(
    "path",
    [
        f"{ALGO}/net.py",
        f"{ALGO}/deep/er/net.py",
        f"{ALGO}/__pycache__/net.py",
        "ann_lib/net.py",
        "ann_lib.py",
        "../bin/net.py",
    ],
)
def test_a_forbidden_import_in_any_file_of_the_distribution_is_refused(
    site: Site, path: str, source: str
) -> None:
    site.algo({path: source}, source="import ann_lib\n" + ALGO_SOURCE)
    message = refused()
    assert path in message and f"imports {source.split()[1]}" in message


def test_a_file_the_record_leaves_out_is_still_linted(site: Site) -> None:
    site.algo({f"{ALGO}/net.py": "import socket\n"}, record=[f"{ALGO}/__init__.py"])
    assert "net.py:1: imports socket" in refused()


# ---------------------------------------------------------------------- another's files


@pytest.mark.parametrize(
    "line",
    [
        "import vth.community_bob.venue",
        "import vth.community_bob.venue as venue",
        "from vth.community_bob import venue",
        "from vth.community_bob.venue import FakeConnector",
        "from vth.community_bob import *",
        "def late():\n    from vth.community_bob.venue import FakeConnector",
        "import importlib\nimportlib.import_module('vth.community_bob.venue')",
        "__import__('vth.community_bob.venue')",
        # a namespace package gives every package below it once anything imported them
        "import vth",
        "import vth as shared",
        "from vth import community_bob",
        "import vth.community_ann.slicer\nX = vth.community_bob.venue.FakeConnector",
        "import vth.community_ann.slicer\nshared = vth",
        # no package of that name is installed
        "import vth.community_bob.missing",
    ],
)
def test_a_name_of_another_distribution_in_the_namespace_is_refused(site: Site, line: str) -> None:
    site.connector()
    site.algo(source=line + "\n" + ALGO_SOURCE)
    message = refused()
    assert "uses vth" in message and "which is not a file of this package" in message


def test_a_relative_import_out_of_the_package_is_refused(site: Site) -> None:
    site.connector()
    site.algo({f"{ALGO}/up.py": "from ...community_bob.venue import FakeConnector\n"})
    assert "relative import beyond its package" in refused()


def test_a_clean_package_of_another_distribution_is_refused_too(site: Site) -> None:
    """Its files are not read, so nothing says that they are clean."""
    site.install("bob.sizes", {"vth/community_bob/sizes/__init__.py": "HALF = 2\n"})
    site.algo(source="from vth.community_bob.sizes import HALF\n" + ALGO_SOURCE)
    assert "uses vth.community_bob.sizes.HALF" in refused()


@pytest.mark.parametrize("parent", ["vth", "vth/community_ann"])
def test_a_namespace_package_with_code_of_no_owner_is_refused(site: Site, parent: str) -> None:
    site.algo()
    site.write(f"{parent}/__init__.py", "import socket\n")
    assert "is not among the files it installed" in refused()


def test_an_entry_point_that_names_another_package_is_refused(site: Site) -> None:
    site.connector()
    site.install(
        "ann.slicer",
        {f"{ALGO}/__init__.py": ALGO_SOURCE},
        "[vector_trading.execution]\nslicer = vth.community_bob.venue:FakeConnector\n",
    )
    assert "'vth.community_bob.venue'" in refused()


# ---------------------------------------------------------------------- links


def test_a_linked_folder_does_not_make_anothers_file_its_own(site: Site) -> None:
    site.connector()
    site.algo(source="from .linked import FakeConnector\n" + ALGO_SOURCE)
    (site.folder / ALGO / "linked").symlink_to(site.folder / OTHER, target_is_directory=True)
    assert "uses vth.community_ann.slicer.linked" in refused()


@pytest.mark.parametrize("name", ["linked.py", "notes.txt"])
def test_a_link_to_anothers_source_file_is_linted_as_source(site: Site, name: str) -> None:
    site.connector()
    site.algo(source="import vth.community_bob.venue\n" + ALGO_SOURCE)
    (site.folder / ALGO / name).symlink_to(site.folder / OTHER / "__init__.py")
    assert f"{name}:1: imports vector_trading.connectors.fake" in refused()


# ---------------------------------------------------------------------- no list of files


@pytest.mark.parametrize("record", ["missing", "empty"])
def test_a_distribution_without_a_list_of_files_is_refused(site: Site, record: str) -> None:
    site.algo()
    path = site.folder / "ann.slicer-1.0.0.dist-info" / "RECORD"
    if record == "missing":
        path.unlink()
    else:
        path.write_text("", encoding="utf-8")
    assert "has no list of installed files" in refused()


def test_an_editable_install_is_refused(
    site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its ``RECORD`` lists a ``.pth`` file and no source file."""
    site.algo(record=["__editable__.ann.pth"])
    site.write("__editable__.ann.pth", "")
    (tmp_path / "src").mkdir()
    (site.folder / "vth").rename(tmp_path / "src" / "vth")
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    assert "Install it without editable mode" in refused()

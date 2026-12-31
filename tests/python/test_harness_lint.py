"""The check of the source of a harness plugin (Spec 29 section 10): what it may import and call, and
that a package with such a finding is refused before any of its code runs."""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

import pytest

from tests.python.test_exec_plugins_namespace import Site
from tests.python.test_harness_registry import DEMO, demo_package, imported, site
from vector_trading.errors import ConfigError
from vector_trading.services.chat import harness_registry as registry
from vector_trading.services.chat.harness_lint import lint_harness, own_package
from vector_trading.services.chat.harnesses import get_driver

__all__ = ["site"]

OWN = "vth.community_ann.demo"


def findings(folder: Path, source: str) -> list[str]:
    file = folder / "plugin.py"
    file.write_text(source, encoding="utf-8")
    return [line.removeprefix(f"{file}:") for line in lint_harness(file, OWN)]


@pytest.mark.parametrize(
    "source",
    [
        DEMO,
        "import json, re\nfrom collections.abc import Iterator\nfrom pathlib import PurePosixPath\n",
        "from . import words\nfrom .words import START\nfrom vth.community_ann.demo import x\n",
        "import collections\nfrom urllib import parse\nfrom urllib.parse import urlsplit\n",
        "from vector_trading.services.chat.harness_contract import Start\n",
        "from vector_trading.services.chat import harness_contract\n",
        "import datetime\nx = datetime.datetime.fromisoformat('2026-12-31')\n",
    ],
)
def test_a_source_that_only_calculates_has_no_finding(tmp_path: Path, source: str) -> None:
    assert findings(tmp_path, source) == []


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("import subprocess", "imports subprocess"),
        ("import os", "imports os"),
        ("from os import environ", "imports os"),
        ("import os.path as p", "imports os.path"),
        ("import socket", "imports socket"),
        ("import httpx", "imports httpx"),
        ("import urllib.request", "imports urllib.request"),
        ("from urllib import request", "imports urllib"),
        ("import threading", "imports threading"),
        ("import asyncio", "imports asyncio"),
        ("import time", "imports time"),
        ("import random", "imports random"),
        ("import ctypes", "imports ctypes"),
        ("import importlib", "imports importlib"),
        ("import pathlib", "imports pathlib"),
        ("from pathlib import Path", "imports pathlib.Path"),
        ("from vector_trading.services.chat import store", "imports vector_trading.services.chat"),
        ("from vector_trading.services.chat.harness_run import Run", "imports vector_trading"),
        ("from vth.community_ann.demonstration import x", "imports vth.community_ann.demo"),
        ("from .. import other", "imports from above its own folder"),
        ("from json import *", "imports everything of json"),
        ("from json import codecs", "imports json.codecs"),
        ("from typing import sys", "imports typing.sys"),
        ("def f():\n    import subprocess", "imports subprocess"),
        ("open('x')", "uses open"),
        ("print('x')", "uses print"),
        ("eval('1')", "uses eval"),
        ("f = exec", "uses exec"),
        ("__import__('os')", "uses __import__"),
        ("getattr(1, 'x')", "uses getattr"),
        ("__builtins__['open']", "uses __builtins__"),
        ("import json\njson.codecs.open('x')", "reads .codecs"),
        ("import re\nre.enum.sys.modules", "reads .sys"),
        ("().__class__.__base__.__subclasses__()", "reads .__subclasses__"),
        ("import datetime\ndatetime.datetime.now()", "reads a clock"),
        ("def (", "cannot be read or parsed"),
        ("x = '\0'", "cannot be read or parsed"),
    ],
)
def test_what_a_plugin_must_not_do_is_found_with_its_line(
    tmp_path: Path, source: str, said: str
) -> None:
    found = findings(tmp_path, source)
    assert any(said in line for line in found), found
    assert all(line.split(":")[0].isdigit() for line in found)


def test_the_package_of_an_entry_point() -> None:
    assert own_package("vth.community_ann.demo.main:Demo") == OWN
    assert own_package("demo_harness.main:Demo") == "demo_harness"


# ------------------------------------------------------------------------ before anything is imported


def refused(site: Site) -> str:
    """Why ``demo-harness`` does not serve, after a check that none of its code ran."""
    registry.forget()
    with pytest.raises(ConfigError) as caught:
        get_driver("demo-harness")
    assert imported() == set(), "code of a refused package ran"
    return str(caught.value)


def test_a_finding_in_any_file_of_the_package_refuses_it_before_its_import(site: Site) -> None:
    demo_package(site)
    assert get_driver("demo-harness").name == "demo-harness"
    for name in [name for name in sys.modules if name.startswith("vth.community_ann")]:
        del sys.modules[name]
    site.write("vth/community_ann/demo/deep/tools.py", "import json\nimport subprocess\n")
    assert "tools.py:2: imports subprocess" in refused(site)


@pytest.mark.parametrize("name", ["fast.so", "old.pyc"])
def test_a_module_that_nobody_can_read_refuses_the_package(site: Site, name: str) -> None:
    demo_package(site)
    site.write(f"vth/community_ann/demo/{name}", "")
    assert f"its file {name} is no Python source" in refused(site)


@pytest.mark.parametrize("stray", ["other_module.py", "start.pth", "vth/community_bob/x.py"])
def test_a_file_outside_the_own_package_refuses_it(site: Site, stray: str) -> None:
    demo_package(site)
    record = site.folder / "ann.demo-1.0.0.dist-info/RECORD"
    record.write_text(f"{record.read_text(encoding='utf-8')}{stray},,\n", encoding="utf-8")
    site.write(stray, "")
    assert "which is not in its own package" in refused(site)


def test_an_entry_point_without_a_package_is_refused(site: Site) -> None:
    demo_package(site)
    folder = site.folder / "vth/community_ann/demo"
    (folder / "__init__.py").unlink()
    folder.rmdir()
    assert "its package cannot be found" in refused(site)
    assert [e.name for e in registry.entry_points() if isinstance(e, metadata.EntryPoint)]

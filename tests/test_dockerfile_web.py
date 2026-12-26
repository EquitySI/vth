"""The web step of the ``Dockerfile`` holds every file outside ``web/`` that the web code imports.

``npm run build`` type-checks the tests too, so one import of a file that the step does not copy
stops the image. No check on GitHub builds the image."""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
#: ``import x from "../a"``, ``export * from "../a"``, ``import "../a"``, ``import("../a")``, ``require("../a")``.
IMPORT = re.compile(r"""(?:\bfrom|\bimport|\brequire)\s*\(?\s*["'](\.{1,2}/[^"'?]+)""")
SUFFIXES = ("", ".ts", ".tsx", ".d.ts", ".js", "/index.ts", "/index.tsx")
CODE = (".ts", ".tsx")


def _imported(name: str) -> str:
    """The tracked file that an import path means."""
    for suffix in SUFFIXES:
        if (ROOT / (name + suffix)).is_file():
            return name + suffix
    raise AssertionError(f"no file for the import {name}")


def outside_files() -> dict[str, str]:
    """Each file outside ``web/`` that the type check reads, with a file that imports it."""
    web = ROOT / "web"
    todo: list[str] = []
    for entry in json.loads((web / "tsconfig.json").read_text(encoding="utf-8"))["include"]:
        path = web / entry
        files = [path] if path.is_file() else sorted(path.rglob("*"))
        todo += [f.relative_to(ROOT).as_posix() for f in files if f.name.endswith(CODE)]
    assert todo
    found: dict[str, str] = {}
    while todo:
        source = todo.pop()
        for target in IMPORT.findall((ROOT / source).read_text(encoding="utf-8")):
            name = posixpath.normpath(posixpath.join(posixpath.dirname(source), target))
            if name.startswith("web/"):
                continue
            name = _imported(name)
            if name not in found:
                found[name] = source
                if name.endswith(CODE):  # what it imports is read too
                    todo.append(name)
    return found


def web_step_copies(dockerfile: str) -> list[tuple[str, str]]:
    """Source and place in the image of each ``COPY`` before ``npm run build`` in the step ``web``."""
    step = re.split(r"(?m)^FROM ", dockerfile.replace("\\\n", " "))
    [web] = [part for part in step if re.match(r"\S+ AS web\n", part)]
    before, build, _ = web.partition("RUN npm run build")
    assert build, "the web step builds, with the type check"
    workdir, copies = "/", []
    for line in before.splitlines():
        words = line.split()
        if words[:1] == ["WORKDIR"]:
            workdir = posixpath.join(workdir, words[1])
        elif words[:1] == ["COPY"]:
            *sources, place = [word for word in words[1:] if not word.startswith("--")]
            into = place.endswith("/")
            place = posixpath.join(workdir, place)
            for source in sources:
                # a folder is copied as its content, a file into a place that ends with a slash
                name = posixpath.basename(source) if into and (ROOT / source).is_file() else ""
                copies.append((source.rstrip("/"), posixpath.normpath(f"{place}/{name}")))
    return copies


def missing(dockerfile: str, files: list[str]) -> list[str]:
    """The files that are not beside ``/web`` in the step as they are beside ``web/`` here."""
    copies = web_step_copies(dockerfile)
    assert ("web", "/web") in copies

    def provided(file: str) -> bool:
        return any(
            (file == source or file.startswith(f"{source}/"))
            and posixpath.normpath(place + file.removeprefix(source)) == f"/{file}"
            for source, place in copies
        )

    return [file for file in files if not provided(file)]


def test_the_web_step_has_every_file_that_web_imports_from_outside() -> None:
    files = outside_files()
    assert "vector_trading/examples/manifest.json" in files, "the search finds the known import"
    lacking = missing((ROOT / "Dockerfile").read_text(encoding="utf-8"), sorted(files))
    assert not lacking, "add a COPY to the web step of the Dockerfile for " + ", ".join(
        f"{file} (imported by {files[file]})" for file in lacking
    )


def test_the_build_context_holds_those_files() -> None:
    patterns = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for file in outside_files():
        parts = file.split("/")
        paths = ["/".join(parts[: i + 1]) for i in range(len(parts))]
        for pattern in patterns:
            plain = pattern.removeprefix("**/")
            names = parts if plain != pattern else paths
            assert not any(fnmatch.fnmatchcase(name, plain) for name in names), (file, pattern)


def test_the_web_step_does_not_copy_the_whole_repository() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "." not in [source for source, _ in web_step_copies(dockerfile)]


@pytest.mark.parametrize(
    ("copy", "lacks"),
    [
        ("", True),
        ("COPY a/b/c.json /a/b/c.json", False),
        ("COPY a/b /a/b", False),
        ("COPY a/b/ ../a/b/", False),
        ("COPY a/b /web/a/b", True),
        ("COPY a/bc /a/bc", True),
        ("COPY --chmod=0644 a /a", False),
        ("RUN npm run build\nCOPY a /a", True),
    ],
)
def test_a_copy_counts_only_before_the_build_and_at_the_right_place(copy: str, lacks: bool) -> None:
    dockerfile = f"FROM node AS web\nWORKDIR /web\nCOPY web/ ./\n{copy}\nRUN npm run build\n"
    assert missing(dockerfile, ["a/b/c.json"]) == (["a/b/c.json"] if lacks else [])

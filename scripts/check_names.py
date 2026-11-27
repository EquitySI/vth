#!/usr/bin/env python3
"""Report every old product, command or repository name outside the allowlist (Spec 36 section 4).

Usage, from anywhere inside the repository:

    python3 scripts/check_names.py                  # every file git lists
    python3 scripts/check_names.py --paths A DIR    # only these files and directories

Prints one sorted line per finding, ``path:line: pattern: text``. Exits 0 with no finding, 1
with any, and 2 on a usage error or a malformed allowlist row. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PATTERNS: tuple[str, ...] = (
    r"\bpbt\b",
    r"\bVectorTrading\b",
    "Polars Trading",
    r"\bvectortrading\b",
    r"\bVT_PBT\b",
    r"EquitySI/vector-trading(?![\w-])",
    r"EquitySI/exec-contrib\b",
    r"EquitySI/connector-contrib\b",
)
COMPILED = tuple(re.compile(p) for p in PATTERNS)
LINE_MARKERS = ("legacy name until 0.3.0", "kept name (Spec 36)")
BLOCK_MARKER = "<!-- names: legacy -->"
ALLOWLIST = Path("scripts") / "names_allowlist.tsv"
BINARY_PROBE = 8192
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


class UsageError(Exception):
    """A bad argument or allowlist row: exit 2."""


@dataclass
class Row:
    number: int
    glob: str
    line: re.Pattern[str]
    used: bool = False


def git(root: Path, *args: str) -> str:
    executable = shutil.which("git")
    if executable is None:
        raise UsageError("git is not installed")
    done = subprocess.run(  # noqa: S603 - argv is built here; paths come after "--"
        [executable, *args], cwd=root, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise UsageError(done.stderr.strip() or f"git {' '.join(args)} failed")
    return done.stdout


def repository_root() -> Path:
    return Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())


def listed(root: Path, *pathspec: str) -> list[str]:
    out = git(
        root,
        "--literal-pathspecs",
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        *pathspec,
    )
    return [p for p in out.split("\0") if p]


def split_lines(text: str) -> list[str]:
    """The lines as ``grep -n`` counts them: only a newline ends one."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def files_to_check(root: Path, paths: list[str] | None) -> list[str]:
    if paths is None:
        return listed(root)
    chosen: list[str] = []
    for given in paths:
        path = Path(given)
        # A link stays itself (only its directory is resolved), so that read_text skips it.
        target = path.parent.resolve() / path.name if path.is_symlink() else path.resolve()
        try:
            relative = target.relative_to(root.resolve()).as_posix()
        except ValueError as exc:
            raise UsageError(f"{given}: outside the repository") from exc
        if target.is_symlink() or target.is_file():
            chosen.append(relative)
        elif target.is_dir():
            chosen.extend(listed(root, relative))
        else:
            raise UsageError(f"{given}: no such file or directory")
    return chosen


def load_allowlist(root: Path) -> list[Row]:
    path = root / ALLOWLIST
    if not path.is_file():
        return []
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        number = data.count(b"\n", 0, exc.start) + 1
        raise UsageError(f"{ALLOWLIST}:{number}: not UTF-8") from exc
    rows: list[Row] = []
    for number, raw in enumerate(split_lines(text), start=1):
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 3 or not all(part.strip() for part in parts):
            raise UsageError(f"{ALLOWLIST}:{number}: need 'path glob<TAB>line regex<TAB>reason'")
        try:
            line = re.compile(parts[1])
        except (re.error, ValueError, OverflowError, RecursionError) as exc:
            raise UsageError(f"{ALLOWLIST}:{number}: bad regex: {exc}") from exc
        rows.append(Row(number, parts[0], line))
    return rows


def skipped(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name.endswith(".lock") or name == "package-lock.json"


def read_text(file: Path) -> str | None:
    """The file's text, or None for a binary file, a link or a file that is gone."""
    if file.is_symlink() or not file.is_file():
        return None
    data = file.read_bytes()
    if b"\0" in data[:BINARY_PROBE]:
        return None
    return data.decode("utf-8", errors="replace")


def block_allowed_lines(lines: list[str]) -> set[int]:
    """Line numbers inside a fenced block that a ``<!-- names: legacy -->`` line precedes.

    Every fenced block is followed, so a marker inside one is only text and allows nothing.
    """
    allowed: set[int] = set()
    pending = False
    allowing = False
    fence = ""
    for number, line in enumerate(lines, start=1):
        if fence:
            if allowing:
                allowed.add(number)
            stripped = line.strip()
            indent = len(line) - len(line.lstrip())
            if indent <= 3 and stripped.startswith(fence) and set(stripped) == {fence[0]}:
                fence = ""
            continue
        if line.strip() == BLOCK_MARKER:
            pending = True
            continue
        if pending and not line.strip():
            continue
        opening = FENCE.match(line)
        # Backticks after a backtick fence make the line inline code, not an opening fence.
        if opening and not (opening[1][0] == "`" and "`" in opening[2]):
            fence = opening[1]
            allowing = pending
            if allowing:
                allowed.add(number)
        pending = False
    return allowed


def findings_in(path: str, text: str, rows: list[Row]) -> list[tuple[str, int, int, str]]:
    lines = split_lines(text)
    in_block = block_allowed_lines(lines) if path.endswith(".md") else set()
    found: list[tuple[str, int, int, str]] = []
    for number, line in enumerate(lines, start=1):
        if number in in_block or any(marker in line for marker in LINE_MARKERS):
            continue
        for index, pattern in enumerate(COMPILED):
            if not pattern.search(line):
                continue
            allowing = [
                r for r in rows if fnmatch.fnmatchcase(path, r.glob) and r.line.search(line)
            ]
            for row in allowing:
                row.used = True
            if not allowing:
                found.append((path, number, index, line.strip()))
    return found


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Report old names outside the allowlist.")
    parser.add_argument(
        "--paths",
        nargs="+",
        action="append",
        metavar="PATH",
        help="check only these files and directories (a directory is listed as git lists it)",
    )
    args = parser.parse_args(argv)
    if args.paths is not None:
        if len(args.paths) > 1:
            parser.error("give --paths once, with every path after it")
        args.paths = args.paths[0]
    return args


def run(argv: list[str]) -> int:
    args = parse_args(argv)
    root = repository_root()
    rows = load_allowlist(root)
    found: list[tuple[str, int, int, str]] = []
    for path in sorted(set(files_to_check(root, args.paths))):
        if skipped(path):
            continue
        text = read_text(root / path)
        if text is not None:
            found.extend(findings_in(path, text, rows))
    for path, number, index, text in sorted(found):
        sys.stdout.write(f"{path}:{number}: {PATTERNS[index]}: {text}\n")
    if args.paths is None:
        for row in rows:
            if not row.used:
                sys.stderr.write(f"stale allowlist row {row.number}\n")
    return 1 if found else 0


def main() -> int:
    try:
        return run(sys.argv[1:])
    except UsageError as exc:
        sys.stderr.write(f"check_names: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())

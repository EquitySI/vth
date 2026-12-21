"""The checker's git runner and the builder of its rule fixtures (Spec 41 section 17.5).

``git`` runs git in an entry's folder with no system or global configuration, no hooks, no prompt
and a timeout; ``materialize`` builds a fixture of ``check_fixtures/`` as an entry folder, and as
a small git history when the fixture has one. ``check`` uses both.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError

__all__ = ["FIXTURES", "FIXTURE_ENTRY", "FIXTURE_FILE", "git", "materialize"]

#: The fixtures of the checker's own rules.
FIXTURES: Final = Path(__file__).with_name("check_fixtures")
_GIT_TIMEOUT: Final = 60
FIXTURE_FILE: Final = "fixture.json"
#: Where a fixture of each type sits in a community repository, unless it names its own folder.
FIXTURE_ENTRY: Final = {
    "execution": "execution/kimnt93.demo",
    "data": "data/kimnt93.demo",
    "broker": "broker/kimnt93.demo",
    "plugin": "plugins/kimnt93/demo",
    "profile": "profiles/kimnt93/demo",
    "dataset": "datasets/kimnt93/demo",
}


def git(entry: Path, *args: str) -> subprocess.CompletedProcess[str]:
    binary = shutil.which("git")
    if binary is None:
        raise ConfigError("--base needs git, which is not installed.")
    env = {
        "PATH": os.environ.get("PATH", ""), "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_GLOBAL": os.devnull, "HOME": str(entry), "LC_ALL": "C",
    }  # fmt: skip
    return subprocess.run(  # noqa: S603
        [binary, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(entry),
         *args],
        capture_output=True, text=True, timeout=_GIT_TIMEOUT, env=env, check=False,
        encoding="utf-8", errors="replace",
    )  # fmt: skip


def _apply(root: Path, change: dict[str, Any]) -> None:
    for rel in change.get("remove", []):
        target = root / rel
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    for rel, content in change.get("files", {}).items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(content) if isinstance(content, list) else str(content)
        target.write_text(text, encoding="utf-8")
    for rel, size in change.get("pad", {}).items():
        target = root / rel
        line = "// " + "x" * 96 + "\n"
        missing = max(0, int(size) - target.stat().st_size)
        target.write_text(
            target.read_text(encoding="utf-8") + line * (missing // len(line) + 1), encoding="utf-8"
        )


def materialize(fixture: Path, dest: Path) -> tuple[str, Path, str | None]:
    """Build the fixture folder ``fixture`` under ``dest``: ``(form, entry folder, base ref)``.

    ``fixture.json`` is ``{"type", "entry", "files", "remove", "pad", "history"}``, ``type`` being
    the form of the base entry (``rules.FORMS``): ``_base/<type>/`` is copied to ``dest/<entry>``
    (by default the folder of ``kimnt93``'s ``demo`` of that type), then the files beside
    ``fixture.json`` and the ``files`` and ``remove`` of the document are applied, and each file of
    ``pad`` grows by comment lines to at least its size in bytes (no large file sits in this
    repository). With ``history`` (a list of such changes) ``dest`` becomes a git repository whose
    first commit is the base ref, and each change is one more commit."""
    document = json.loads((fixture / FIXTURE_FILE).read_text(encoding="utf-8"))
    type_ = str(document["type"])
    entry = dest / str(document.get("entry") or FIXTURE_ENTRY[type_])
    shutil.copytree(FIXTURES / "_base" / type_, entry)
    for item in sorted(fixture.rglob("*")):
        rel = item.relative_to(fixture)
        if item.is_file() and rel.as_posix() != FIXTURE_FILE:
            (entry / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, entry / rel)
    _apply(entry, document)
    history = document.get("history")
    if not history:
        return type_, entry, None
    ident = ["-c", "user.name=vth-check", "-c", "user.email=check@vth.invalid"]
    git(dest, "init", "-q")
    git(dest, "add", "-A")
    git(dest, *ident, "commit", "-q", "-m", "base")
    base = git(dest, "rev-parse", "HEAD").stdout.strip()
    for n, change in enumerate(history):
        _apply(entry, change)
        git(dest, "add", "-A")
        git(dest, *ident, "commit", "-q", "-m", f"change {n + 1}")
    return type_, entry, base

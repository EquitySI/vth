"""Read the folder of one version of a repository with git and write its files as plain files.

This is the one place a source touches git: anonymous git over https to the repository's host,
with the settings of Spec 37 section 7 (no redirects, no Git LFS, no prompt), through the clone
and the checks of the JS installer (``plugin_js``): a submodule, a link, a name that is no plain
file name, a type that is not allowed, a Git LFS file, and more files or bytes than a plugin may
have are all refused. The folder is read at the commit of the release the catalog names, or, for a
version without a commit, at the head of the repository, which is never older than the catalog the
person saw.
"""

from __future__ import annotations

from pathlib import Path

from vector_trading.errors import ConfigError
from vector_trading.services import plugin_js
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_js_store import MANIFEST

__all__ = ["stage_folder"]


def stage_folder(url: str, folder: str, name: str, into: Path, commit: str | None = None) -> str:
    """The commit that ``folder`` of ``url`` was read at, after its files are written into the
    empty folder ``into``. ``name`` is the plugin's slug: the manifest must name it. Without a
    ``commit`` the head is read."""
    rules._require_git(url)
    commit = rules._resolve_head(url) if commit is None else rules._check_commit(commit)
    source = f"{url} at {commit}"
    with rules._clone(url, commit, folder) as (look, tree, blob):
        listing = ["git", "-C", look, "ls-tree", "-r", "-l", "-z", "--full-tree", commit]
        done = rules._run([*listing, "--", f"{folder}/"], timeout=rules.FETCH_TIMEOUT)
        if done.returncode != 0:
            raise rules._git_failed(url, done)
        files: list[tuple[str, str, int]] = []
        blobs: dict[str, str] = {}
        for record in filter(None, (done.stdout or "").split("\0")):
            meta, _, entry = record.partition("\t")
            fields = meta.split()
            rel = entry[len(folder) + 1 :]
            size = int(fields[3]) if len(fields) == 4 and fields[3].isdigit() else 0
            files.append((rel, fields[0], size))
            blobs[rel] = fields[2]
        _checks, problems = plugin_js._assess(source, files)
        if problems:
            raise ConfigError(problems[0].partition(": ")[2])
        rules._refuse_lfs(source, tree, blob)
        found = blob(blobs[MANIFEST]) if MANIFEST in blobs else None
        plugin_js._manifest(source, name, None, found)
        plugin_js._unpack(look, commit, folder, into, files, url)
    return commit

"""What the plugin pages say about the changes PLG-14, PLG-42 and PLG-43 built (PLG-11 follow-up):
the change by click and the pairing of the page, and a package built from its source (the
prebuilt wheel was withdrawn by FINAL-02). The commands and links of the same pages are checked by
``test_extending_docs.py``."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RELEASES = REPO / "docs" / "extending" / "releases.md"
PLUGINS = REPO / "docs" / "cli" / "14_plugins.md"


def _section(path: Path, number: int) -> str:
    parts = re.split(r"^## (\d+)\. .*$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    sections = dict(zip(parts[1::2], parts[2::2], strict=True))
    return sections[str(number)]


def test_the_pages_say_who_may_change_by_click_and_how_a_page_pairs() -> None:
    """The release page and the plugins page link the API page, say which items need a paired
    page, and no longer call the change by click unbuilt."""
    release = _section(RELEASES, 8)
    plugins = PLUGINS.read_text(encoding="utf-8")
    assert "## 8. Changes by click" in RELEASES.read_text(encoding="utf-8")
    for text in (release, plugins):
        assert "](../api/plugins-changes.md)" in text
        assert "15 minutes" in text and "paired" in text and "JS plugin" in text
        assert "is not built yet: the Plugins page" not in text
    assert "terminal it runs in" in release and "Bots, scheduler workers" in plugins
    assert (REPO / "docs" / "api" / "plugins-changes.md").is_file()


def test_the_pages_say_a_package_is_built_from_its_source() -> None:
    """No package installs from a wheel any more: one an older vth installed shows `other`, and
    the pages say how to build it again from its source."""
    release = _section(RELEASES, 6)
    plugins = PLUGINS.read_text(encoding="utf-8")
    for text in (release, plugins):
        assert "`other`" in text and "from its source" in text
        assert "`wheel`" not in text and "wheel-installs.jsonl" not in text
    assert "vth plugins install <id> --version <version>" in release
    assert "PY-ONLY" in release

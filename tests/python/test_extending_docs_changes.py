"""What the plugin pages say about the changes PLG-14, PLG-42 and PLG-43 built (PLG-11 follow-up):
the change by click and the pairing of the page, and the update of a package installed from a
prebuilt wheel. The commands and links of the same pages are checked by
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


def test_the_pages_say_how_a_package_installed_from_a_wheel_updates() -> None:
    """A wheel install has a `wheel` source that `update` reads; an older one shows `other`."""
    release = _section(RELEASES, 6)
    plugins = PLUGINS.read_text(encoding="utf-8")
    for text in (release, plugins):
        assert "`wheel`" in text and "`other`" in text
    assert "vth plugins install <id> --version <version>" in release
    assert "wheel-installs.jsonl" in plugins

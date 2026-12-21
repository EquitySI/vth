"""A URL shown in the plugin list, the catalog's ``installed_from`` and the JS plugin store holds
its scheme, host (with port) and path only: no user, password, query or fragment (Spec 37
section 3, Spec 41 section 16.1)."""

from __future__ import annotations

import pytest

from vector_trading.services import plugin_js_store
from vector_trading.services.plugin_check import _strip_url


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://u:p@host.example:8443/o/r.git?token=x#frag", "https://host.example:8443/o/r.git"),
        ("https://host.example/o/r", "https://host.example/o/r"),
        ("https://Me@GIT.Example.test/o/r?ref=main", "https://git.example.test/o/r"),
        ("git+https://u:p@host.example/o/r.git#egg=pkg", "git+https://host.example/o/r.git"),
        ("https://u:p@[2001:db8::1]:8443/o/r?x=1", "https://[2001:db8::1]:8443/o/r"),
        ("https://[::1]/o/r#top", "https://[::1]/o/r"),
        ("https:///o/r?token=x", "https:///o/r"),
        ("/srv/o/r?token=x", "/srv/o/r"),
        ("", ""),
    ],
)
def test_a_url_keeps_scheme_host_port_and_path_only(url: str, shown: str) -> None:
    assert _strip_url(url) == shown


@pytest.mark.parametrize("url", ["file:///src/my%20pkg", "file:///src/pkg", "git+file:///src/r"])
def test_a_file_url_is_unchanged(url: str) -> None:
    assert _strip_url(url) == url


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://u:p@host.example:99999/o/r?token=x#f", "https://host.example:99999/o/r"),
        ("https://u:p@[bad/o/r?token=x", "https://[bad/o/r"),
        ("https://host.example:port/o#token=x", "https://host.example:port/o"),
    ],
)
def test_a_url_that_does_not_parse_is_cut_before_its_query_and_has_no_user(
    url: str, shown: str
) -> None:
    assert _strip_url(url) == shown


def test_a_shown_url_has_no_control_character_and_is_bounded() -> None:
    shown = _strip_url("https://host.example/o/r\x1b[31m" + "a" * 5000 + "?token=x")
    assert "\x1b" not in shown and "token" not in shown
    assert len(shown) <= 500


def test_the_js_plugin_store_records_take_the_same_form() -> None:
    url = "https://u:p@host.example:8443/o/r.git?token=x#frag"
    git = plugin_js_store._source_of({"kind": "git", "url": url, "folder": "js/x"})
    catalog = plugin_js_store._source_of(
        {"kind": "catalog", "id": "github", "url": url, "index_commit": "a" * 40}
    )
    item = plugin_js_store._item_source({"source": {"kind": "git", "url": url}}, "b" * 40)
    assert git["url"] == catalog["url"] == "https://host.example:8443/o/r.git"
    assert item == {"kind": "git", "url": "https://host.example:8443/o/r.git", "commit": "b" * 40}

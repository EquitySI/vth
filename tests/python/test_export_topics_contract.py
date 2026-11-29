"""The feed and the key store name the same topics (Spec 38 section 4.3)."""

from __future__ import annotations

from vector_trading.services import export, export_keys


def test_the_feed_topics_are_the_key_topics() -> None:
    assert set(export.TOPICS) == set(export_keys.TOPICS)
    assert len(export.TOPICS) == len(export_keys.TOPICS) == 5

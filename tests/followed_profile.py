"""An account that follows an execution profile, for the tests of what does not follow one."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from exec_algos import EvenSteps, installed

from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import Settings, load_settings

PROFILE = """\
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Try
summary: Two slices that cross.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10m
  pace: 5m
  latest_end: {after: 12m, before_close: none}
  pauses: none
  at_end: cancel
  last_order_before: none
price: {first: cross, rest_for: none, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.5, value: none}, volume_share: none}
data: {max_quote_age: 2s}
"""


def follow_a_profile(home: Path, account: str) -> Settings:
    """``account`` follows ``local/try@1.0.0``, as a person picks it with ``vth exec profiles
    use``."""
    settings = load_settings({"VT_HOME": str(home)})
    store.publish(settings, store.LOCAL, PROFILE.encode(), source={"kind": "file"})
    with installed(EvenSteps()):
        profile_choice.pick(settings, account, "local/try", datetime(2026, 7, 1, tzinfo=UTC))
    return settings

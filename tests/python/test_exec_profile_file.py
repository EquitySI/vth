"""The file of an execution profile, ``vt.exec.profile.v1`` (Spec 44 sections 2 to 4): every field is
written down, nothing is filled in, and a file that contradicts itself is refused."""

from __future__ import annotations

import pytest

from vector_trading.services.execution.errors import ExecutionProfileInvalid
from vector_trading.services.execution.profiles.read import read_profile

FUTURES = """\
schema: vt.exec.profile.v1
id: futures-even
version: 1.0.0
title: Futures, even slices
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["09:00-11:30", "13:00-14:30"]
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: 5m}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: passive, rest_for: 20s, cross_when_behind: 1}
size: {largest_slice: {share_of_order: 0.2, value: none}, volume_share: none}
data: {max_quote_age: 3s}
"""


def test_a_file_without_at_end_is_refused_with_the_name_of_the_field() -> None:
    with pytest.raises(ExecutionProfileInvalid) as refused:
        read_profile(FUTURES.replace("  at_end: last-order\n", ""))
    assert refused.value.code == "EXEC_PROFILE_INVALID"
    assert refused.value.details["field"] == "timing.at_end"
    assert "timing.at_end" in str(refused.value)

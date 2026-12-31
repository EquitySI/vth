"""What each rule of an execution profile says to a person (Spec 44 section 5): one sentence for
each field of the table, with the values of the profile, and its kind.

The kind comes from ``model.KIND_OF`` alone. The sentences are English; a client shows them as they
are, so the command line and a page say the same.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any, Final

from vector_trading.services.execution.profiles.model import KIND_OF, WEEK, ExecutionProfile, Span

__all__ = ["document", "rules"]

_DAYS: Final = dict(
    zip(
        WEEK,
        ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
        strict=True,
    )
)


def rules(profile: ExecutionProfile) -> list[dict[str, str]]:
    """One row for each rule, ``{field, kind, text}``, in the order of ``KIND_OF``."""
    return [
        {"field": field, "kind": kind, "text": _SENTENCES[field](profile)}
        for field, kind in KIND_OF.items()
    ]


def document(profile: ExecutionProfile) -> dict[str, Any]:
    """The key ``execution_profile`` of ``vt.plugins.entry.v1``: ``file`` holds the fields nested as
    in the file and ``rules`` the rows of ``rules``."""
    return {"file": dict(profile.values), "rules": rules(profile)}


def _time(value: timedelta) -> str:
    """A duration in words: ``1 minute``, ``90 seconds``, ``0.5 seconds``."""
    seconds = value.total_seconds()
    for unit, name in ((3600, "hour"), (60, "minute"), (1, "second")):
        if seconds % unit == 0:
            count = int(seconds // unit)
            return f"{count} {name}{'' if count == 1 else 's'}"
    return f"{seconds:g} seconds"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _spans(spans: tuple[Span, ...]) -> str:
    return _list([str(span) for span in spans])


def _algorithm(profile: ExecutionProfile) -> str:
    algo = profile.algorithm
    options = ", ".join(f"{key} = {value}" for key, value in algo.options.items())
    end = f"with {options}" if options else "without options"
    return f"The algorithm {algo.name}, major version {algo.version}, works the order {end}."


def _hours(profile: ExecutionProfile) -> str:
    hours = profile.timing.hours
    if hours is None:
        return "Orders may go out at any time, on every day."
    days = _list([_DAYS[WEEK[day]] for day in hours.days])
    return (
        f"Orders go out only on {days}, {_spans(hours.sessions)}, in the time zone "
        f"{hours.timezone}; holidays are not known."
    )


def _window(profile: ExecutionProfile) -> str:
    return f"The order is planned over {_time(profile.timing.window)} of trading time."


def _pace(profile: ExecutionProfile) -> str:
    count = profile.slices
    many = "1 slice" if count == 1 else f"{count} slices"
    return f"One slice every {_time(profile.timing.pace)}, so {many} in the whole window."


def _latest_end(profile: ExecutionProfile) -> str:
    end = profile.timing.latest_end
    parts = []
    if end.after is not None:
        parts.append(f"{_time(end.after)} of trading time after its start")
    if end.before_close is not None:
        parts.append(f"{_time(end.before_close)} before the last close of the day")
    if not parts:
        return "The run ends at the last close of the day at the latest."
    earlier = ", whichever comes first" if len(parts) == 2 else ""
    return f"The run ends at the latest {' or '.join(parts)}{earlier}."


def _pauses(profile: ExecutionProfile) -> str:
    if not profile.timing.pauses:
        return "There is no pause inside the hours."
    return f"No order goes out in the pauses {_spans(profile.timing.pauses)}."


def _at_end(profile: ExecutionProfile) -> str:
    return {
        "last-order": "At the end one last order that crosses the spread is sent for the rest, "
        "inside every hard rule.",
        "cancel": "At the end the open order is taken back and the run is reported as not filled "
        "when something is left.",
        "leave": "At the end the open order is taken back and the rest of the order is left and "
        "reported.",
    }[profile.timing.at_end]


def _last_order(profile: ExecutionProfile) -> str:
    kept = profile.timing.last_order_before
    if kept is None:
        return "No time is kept for a last order, because none is sent."
    return f"The last order goes out {_time(kept)} before the latest end."


def _first(profile: ExecutionProfile) -> str:
    if profile.price.first == "passive":
        return "A slice first rests at the best price of its own side."
    return "A slice crosses the spread at once, at the best price of the other side."


def _rest_for(profile: ExecutionProfile) -> str:
    rest = profile.price.rest_for
    if rest is None:
        return "No order rests, because every slice crosses the spread."
    return f"A passive order rests for {_time(rest)}, then it is taken back."


def _cross(profile: ExecutionProfile) -> str:
    behind = profile.price.cross_when_behind
    if behind is None:
        return "The run does not cross the spread to catch up with its pace."
    many = "1 slice" if behind == 1 else f"{behind} slices"
    return f"The run crosses the spread when it is {many} or more behind its pace."


def _largest(profile: ExecutionProfile) -> str:
    size = profile.size
    value = (
        "there is no limit in value"
        if size.value is None
        else f"at most {size.value} in the currency of the caps"
    )
    return f"One slice is at most {size.share_of_order} of the order; {value}."


def _volume(profile: ExecutionProfile) -> str:
    volume = profile.size.volume_share
    if volume is None:
        return "The volume of the market does not limit a slice."
    return (
        f"The run takes at most {volume.share} of the volume that was traded in the last "
        f"{_time(volume.over)} of trading time."
    )


def _age(profile: ExecutionProfile) -> str:
    return f"An order goes out only on a quote that is at most {_time(profile.max_quote_age)} old."


_SENTENCES: Final[Mapping[str, Callable[[ExecutionProfile], str]]] = {
    "algorithm": _algorithm,
    "timing.hours": _hours,
    "timing.window": _window,
    "timing.pace": _pace,
    "timing.latest_end": _latest_end,
    "timing.pauses": _pauses,
    "timing.at_end": _at_end,
    "timing.last_order_before": _last_order,
    "price.first": _first,
    "price.rest_for": _rest_for,
    "price.cross_when_behind": _cross,
    "size.largest_slice": _largest,
    "size.volume_share": _volume,
    "data.max_quote_age": _age,
}

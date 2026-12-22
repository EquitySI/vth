"""The contract step of the community checker (``check.py``, step 4): the entry's code runs on
its own fixtures, offline. A package's entry points are imported and checked (a source loads its
fixture request through a transport that serves only ``tests/fixtures/check.json``, and replays
its recorded stream through ``append_bars``, ``check_stream``), a profile
builds a trading calendar in the core, a dataset's requests are planned by the core's sources
over a transport that refuses every request, and a plugin's code is read for its
``vth.ui.setStatus`` calls (nothing of it runs here; the community repository's mock host runs
it). This imports and runs the author's code in this process: ``--static`` skips it."""

from __future__ import annotations

import contextlib
import importlib
import json
import re
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import httpx

from vector_trading.extensions.check_stream import poll_problems, replay_stream
from vector_trading.extensions.contracts import GROUP_OF_KIND, DownloadRequest, Http, parse_dataset
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.extensions.profile_file import parse_profile_file
from vector_trading.extensions.rules import KIND_OF, PACKAGE_FORMS, Finding

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = ["fixture_time", "step_contract"]

_CALENDAR_WEEK: Final = ("2026-01-05", "2026-01-11")
_CHECK_FIXTURE: Final = "tests/fixtures/check.json"
#: The states a plugin may report with ``vth.ui.setStatus`` (Spec 41 section 8.4).
STATUS_STATES: Final = ("running", "disconnected")
_SET_STATUS = re.compile(r"\bvth\.ui\.setStatus\s*\(\s*")
_LITERAL_STATE = re.compile(r"""\{[^{}]*?\bstate\s*:\s*(["'`])([^"'`\n]{0,40})\1""")
_RELATIVE_DAYS = re.compile(r"-([0-9]{1,5})d")
_RELATIVE_MAX_DAYS: Final = 3650


@contextlib.contextmanager
def _imported(entry: Path) -> Iterator[None]:
    """``<entry>/src`` importable for the duration, and the ``vth`` namespace forgotten before and
    after, so that two entries never see each other's modules."""

    def forget() -> None:
        for name in [n for n in sys.modules if n == "vth" or n.startswith("vth.")]:
            del sys.modules[name]
        importlib.invalidate_caches()

    saved = list(sys.path)
    forget()
    sys.path.insert(0, str(entry / "src"))
    try:
        yield
    finally:
        sys.path[:] = saved
        forget()


def _load(value: str) -> Any:
    module, _, attribute = value.partition(":")
    target: Any = importlib.import_module(module.strip())
    for part in attribute.strip().split("."):
        if part:
            target = getattr(target, part)
    return target


def _entry_points(subject: Subject) -> list[str]:
    if subject.package is None:
        return []
    points = subject.project.get("entry-points", {})
    values = points.get(GROUP_OF_KIND[KIND_OF[subject.type]]) if isinstance(points, dict) else None
    return [str(values[key]) for key in sorted(values)] if isinstance(values, dict) else []


def _fixture_http(entry: Path) -> tuple[Http, dict[str, Any], Any] | str:
    """The fixture transport of a source, its request and its recorded stream (``None`` when
    there is none): ``tests/fixtures/check.json`` is ``{"request": {market, symbols, interval,
    start, end}, "responses": [{url, status, json | text}], "stream": [[update, ...], ...]}``
    (``stream`` is optional, ``check_stream``). A request is answered by the first response whose
    ``url`` starts the request's URL; any other request is refused, as a network is never
    reached."""
    path = entry / _CHECK_FIXTURE
    if not path.is_file() or path.is_symlink():
        return f"there is no {_CHECK_FIXTURE}: give the fixture request and responses."
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        answers = list(document["responses"])
        wanted = dict(document["request"])
        stream = document.get("stream")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"{_CHECK_FIXTURE} is not a fixture ({type(exc).__name__})."

    def serve(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for answer in answers:
            if isinstance(answer, dict) and url.startswith(str(answer.get("url", "\0"))):
                status = int(answer.get("status", 200))
                if "json" in answer:
                    body = json.dumps(answer["json"])  # NaN and infinity stay as JSON allows
                    headers = {"Content-Type": "application/json"}
                    return httpx.Response(status, text=body, headers=headers)
                return httpx.Response(status, text=str(answer.get("text", "")))
        raise httpx.ConnectError(f"no fixture answers {url[:120]}", request=request)

    return Http(transport=httpx.MockTransport(serve), retries=0), wanted, stream


def fixture_time(text: Any, today: date) -> datetime:
    """A ``start`` or ``end`` of ``check.json``: an ISO date or datetime (UTC when it names no
    zone), or a date relative to ``today`` (the UTC day the check runs), at 00:00 UTC: ``today``,
    or ``-<N>d`` for N days before it (N from 1 to 3650). The recorded responses are served as
    they are: a relative date moves the request, never the vendor's rows."""
    value = str(text).strip()
    if value == "today":
        return datetime.combine(today, datetime.min.time(), UTC)
    relative = _RELATIVE_DAYS.fullmatch(value)
    if relative is not None:
        days = int(relative.group(1))
        if not 1 <= days <= _RELATIVE_MAX_DAYS:
            raise ValueError(f"{value!r}: N in -<N>d is from 1 to {_RELATIVE_MAX_DAYS}.")
        return datetime.combine(today - timedelta(days=days), datetime.min.time(), UTC)
    try:
        when = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{value!r} is not a date: use an ISO date or datetime, today or -<N>d."
        ) from exc
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _run_source(subject: Subject, cls: Any) -> list[Finding]:
    from vector_trading.extensions import testing

    out: list[Finding] = []
    try:
        testing.check_source(cls)
    except testing.ExtensionCheckError as exc:
        return [Finding("src", 0, "CON-SOURCE", p) for p in exc.problems]
    modes = subject.package.modes if subject.package is not None else None
    out.extend(Finding("src", 0, "CON-POLL", p) for p in poll_problems(cls(_offline()), modes))
    built = _fixture_http(subject.entry)
    if isinstance(built, str):
        return [*out, Finding(_CHECK_FIXTURE, 0, "CON-FRAME", built)]
    http, wanted, stream = built
    today = datetime.now(UTC).date()
    try:
        request = DownloadRequest(
            source=cls.id,
            market=str(wanted["market"]),
            symbols=[str(s) for s in wanted["symbols"]],
            interval=str(wanted["interval"]),
            start=fixture_time(wanted["start"], today),
            end=fixture_time(wanted["end"], today),
        )
        frame = cls(http).load(request, None)
    except Exception as exc:  # the author's code: any failure is a finding
        out.append(
            Finding(_CHECK_FIXTURE, 0, "CON-FRAME", f"load failed: {type(exc).__name__}: {exc}")
        )
        return out
    broken = testing.check_frame(frame)
    out.extend(Finding(_CHECK_FIXTURE, 0, "CON-FRAME", problem) for problem in broken)
    if not broken:
        streams = cls.streams is True
        for problem in replay_stream(stream, request, frame, streams=streams):
            out.append(Finding(_CHECK_FIXTURE, 0, "CON-STREAM", problem))
    return out


def _run_package(subject: Subject) -> list[Finding]:
    from vector_trading.extensions import testing

    out: list[Finding] = []
    rule_id = {"data": "CON-SOURCE", "execution": "CON-ALGO", "broker": "CON-CONNECTOR"}
    with _imported(subject.entry):
        for value in _entry_points(subject):
            try:
                target = _load(value)
            except Exception as exc:  # the author's import
                out.append(
                    Finding("pyproject.toml", 0, rule_id[subject.type],
                            f"importing {value} failed: {type(exc).__name__}: {exc}")
                )  # fmt: skip
                continue
            if subject.type == "data":
                out.extend(_run_source(subject, target))
                continue
            try:
                items = _targets(subject.type, target, value)
            except Exception as exc:  # the author's factory, or the loader's shape rule
                out.append(
                    Finding("src", 0, rule_id[subject.type],
                            f"entry point {value}: {type(exc).__name__}: {exc}")
                )  # fmt: skip
                continue
            if not items:
                what = "algorithm" if subject.type == "execution" else "connector"
                out.append(
                    Finding("src", 0, rule_id[subject.type],
                            f"entry point {value} names no {what}.")
                )  # fmt: skip
            for item in items:
                try:
                    if subject.type == "execution":
                        testing.check_algo(item, lint=False)
                    else:
                        testing.check_connector(item)
                except testing.ExtensionCheckError as exc:
                    out.extend(Finding("src", 0, rule_id[subject.type], p) for p in exc.problems)
    return out


def _targets(type_: str, target: Any, value: str) -> list[Any]:
    """What one entry point stands for, read as the core's loader reads it: a class (or an
    algorithm instance), a zero-argument callable that returns one or a list, tuple or set of
    them, or (a connector) such a collection itself. A set is taken in the order of its names."""
    if type_ == "execution":
        from vector_trading.services.execution import plugins as execution_plugins

        package = value.partition(":")[0].strip()
        return execution_plugins._expand(target, package)
    found = target
    if not isinstance(found, type) and callable(found):
        found = found()
    if isinstance(found, list | tuple):
        return list(found)
    if isinstance(found, set | frozenset):
        return sorted(found, key=lambda item: str(getattr(item, "__qualname__", item)))
    return [found]


def _run_profile(subject: Subject) -> list[Finding]:
    from vector_trading import _core
    from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

    out: list[Finding] = []
    for version in subject.versions:
        path = f"{version}/profile.yaml"
        text = subject.files.text(path) or ""
        if subject.built_in is not None:
            path = f"built_in {subject.built_in}"
            text = (BUILTIN_DIR / f"{subject.built_in}.yaml").read_text(encoding="utf-8")
        try:
            if subject.built_in is None:
                text = parse_profile_file(text).setup  # the setup object the core loads
            profile = parse_profile(text)
            days = _core.TradingCalendar(profile).trading_days(*_CALENDAR_WEEK)
        except Exception as exc:  # the core's loader reports every problem in its message
            out.append(Finding(path, 0, "CON-PROFILE", f"{type(exc).__name__}: {exc}"[:500]))
            continue
        if not days:
            out.append(
                Finding(path, 0, "CON-PROFILE",
                        f"has no trading day from {_CALENDAR_WEEK[0]} to {_CALENDAR_WEEK[1]}.")
            )  # fmt: skip
    return out


def _offline() -> Http:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the checker is offline", request=request)

    return Http(transport=httpx.MockTransport(refuse), retries=0)


def _run_dataset(subject: Subject) -> list[Finding]:
    from vector_trading.services.sources.binance import BinanceSource
    from vector_trading.services.sources.dnse import DnseSource
    from vector_trading.services.sources.yahoo import YahooSource

    classes: dict[str, Any] = {"binance": BinanceSource, "dnse": DnseSource, "yahoo": YahooSource}
    out: list[Finding] = []
    for version in subject.versions:
        path = f"{version}/dataset.json"
        recipe = parse_dataset(subject.files.text(path) or "")
        for n, item in enumerate(recipe.requests):
            where = f"requests[{n}]"
            source = classes[item.source](_offline())
            if item.group is not None:
                if item.market not in [m.id for m in source.markets]:
                    out.append(
                        Finding(path, 0, "CON-DATASET",
                                f"{where}: {item.source} has no market {item.market}.")
                    )  # fmt: skip
                continue
            start = datetime.combine(date.fromisoformat(item.start), datetime.min.time(), UTC)
            request = DownloadRequest(
                source=item.source,
                market=item.market,
                symbols=list(item.symbols),
                interval=item.interval,
                start=start,
                end=start + timedelta(days=30),
            )
            try:
                source.check(request)
                chunks = source.plan(request)
            except Exception as exc:  # the core's sources refuse with their own errors
                out.append(Finding(path, 0, "CON-DATASET", f"{where}: {type(exc).__name__}: {exc}"))
                continue
            if not chunks:
                out.append(Finding(path, 0, "CON-DATASET", f"{where}: plans no chunk."))
    return out


def _status_calls(path: str, text: str) -> tuple[int, list[Finding]]:
    """The ``vth.ui.setStatus`` calls of one file, and a finding for each whose argument is a
    string or names a literal state that is not one of ``STATUS_STATES``."""
    out: list[Finding] = []
    calls = list(_SET_STATUS.finditer(text))
    for call in calls:
        line = text.count("\n", 0, call.start()) + 1
        rest = text[call.end() : call.end() + 400]
        if rest[:1] in ("'", '"', "`"):
            out.append(
                Finding(path, line, "CON-PLUGIN",
                        "calls vth.ui.setStatus with a string; it takes {state, detail}, state "
                        "\"running\" or \"disconnected\".")
            )  # fmt: skip
            continue
        literal = _LITERAL_STATE.match(rest)
        if literal is not None and literal.group(2) not in STATUS_STATES:
            out.append(
                Finding(path, line, "CON-PLUGIN",
                        f"calls vth.ui.setStatus with state {literal.group(2)!r}; state is "
                        "\"running\" or \"disconnected\".")
            )  # fmt: skip
    return len(calls), out


def _run_plugin(subject: Subject) -> list[Finding]:
    """What the core can see of a plugin's run without running it: each version calls
    ``vth.ui.setStatus`` in its code (not its tests) and never with a wrong state. The community
    repository's mock host runs the version and reports what it does under the same rule id."""
    out: list[Finding] = []
    for version in subject.versions:
        manifest = parse_js_manifest(subject.files.text(f"{version}/vth-plugin.json") or "")
        calls = 0
        for path, text in subject.files.texts():
            parts = path.split("/")
            if parts[0] != version or "tests" in parts[1:-1] or not path.endswith((".js", ".mjs")):
                continue
            found, problems = _status_calls(path, text)
            calls += found
            out.extend(problems)
        if not calls:
            out.append(
                Finding(f"{version}/{manifest.entry}", 0, "CON-PLUGIN",
                        "never calls vth.ui.setStatus; call it once it has rendered.")
            )  # fmt: skip
    return out


def step_contract(subject: Subject) -> list[Finding]:
    if not subject.manifest_ok or not subject.syntax_ok:
        return []
    if subject.type in PACKAGE_FORMS:
        return _run_package(subject)
    if subject.type == "profile":
        return _run_profile(subject)
    if subject.type == "dataset":
        return _run_dataset(subject)
    if subject.type == "plugin":
        return _run_plugin(subject)
    return []

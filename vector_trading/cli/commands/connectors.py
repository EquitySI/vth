"""``connectors`` commands: accounts, auth steps, the live guard and orders (Spec 33 section 10).

Every command calls ``vector_trading.connectors.service.ConnectorService``; the guard, the auth
machine and the order audit live there, never here. This module only collects inputs, picks the
output form and reads the process environment, which no connector module does (Spec 19 section 3):
``VT_CONNECTORS_KEY`` reaches the credential store and ``VT_CONNECTORS_<ID>_<FIELD>`` the service.

Secrets come from ``--fields-file PATH`` (a 0600 JSON object) or ``--fields-file -`` (stdin), so
they stay out of the process list and the shell history; ``--field name=value`` is for tests and
non-secret values. ``--fields-env-file PATH`` (a 0600 env file) gives the API key and secret of the
demo connectors only, from the fixed names of ``connectors.env_aliases``. A missing field is
prompted for only when stdin is a terminal; otherwise the command fails with ``CONNECTOR_CONFIG``
naming the missing fields. No value is ever printed.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

import json
import os
import re
import signal
import sys
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, TypeVar

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import EXIT_CHECK, EXIT_OK, Env, Result, cmd

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector
    from vector_trading.connectors.models import AuthStep, Environment, FieldSpec
    from vector_trading.connectors.service import AccountRef, ConnectorService

__all__ = ["add"]

T = TypeVar("T")

connectors_app = typer.Typer(
    help="Live connectors: accounts, authentication, the live guard and orders.",
    no_args_is_help=True,
)

#: ``connectors auth`` left a step that waits for a person: the account is not signed in yet.
EXIT_CODE_NEEDED = 6

#: Seconds between two looks at the cancel token while a venue call runs.
_CANCEL_POLL = 0.05

Target = Annotated[str, typer.Argument(help="The account, written <connector>:<account>.")]
FieldOpt = Annotated[
    list[str] | None,
    typer.Option(
        "--field",
        help="A field as name=value (repeat). For tests and non-secret values; "
        "use --fields-file for secrets.",
    ),
]
FieldsFile = Annotated[
    str | None,
    typer.Option(
        "--fields-file",
        help="A JSON object of field values: a 0600 file (on your own terminal only), or - "
        "for stdin.",
    ),
]
FieldsEnvFile = Annotated[
    str | None,
    typer.Option(
        "--fields-env-file",
        help="An env file (0600, on your own terminal only) holding BINANCE_API_KEY and "
        "BINANCE_API_SECRET for binance-demo or binance-sandbox, or DNSE_API_KEY and "
        "DNSE_API_SECRET for dnse-sandbox or dnse-lightspeed-api-v2-sandbox. Only those names are "
        "read; every other connector is refused.",
    ),
]


# -- the service -----------------------------------------------------------------------------------


def _classes() -> dict[tuple[str, "Environment"], type["Connector"]]:
    from vector_trading.connectors import registry

    return registry.discover()


def _classes_by_id() -> dict[str, type["Connector"]]:
    """One class per id, for the descriptor-only paths; a half never shadows the other."""
    classes: dict[str, type[Connector]] = {}
    for cls in _classes().values():
        classes.setdefault(cls.id, cls)
    return classes


def _environment(environment: str) -> "Environment":
    from vector_trading.connectors.models import Environment

    try:
        return Environment(str(environment).upper())
    except ValueError:
        raise _config_error(
            f"environment '{environment}' must be sandbox or live.", "environment"
        ) from None


def _connector_class(connector_id: str, environment: "Environment") -> type["Connector"]:
    """The class a new account would use; never the alias of an older account."""
    from vector_trading.connectors import registry

    return registry.resolve(connector_id, environment)


def _account_class(connector_id: str, environment: "Environment") -> type["Connector"]:
    """The class of a stored account (Spec 34, section 12.4)."""
    from vector_trading.connectors import registry

    return registry.resolve_account(connector_id, environment)


def _overrides() -> dict[str, dict[str, str]]:
    """``VT_CONNECTORS_<ID>_<FIELD>`` values per connector; the CLI is the one env reader."""
    from vector_trading.connectors import registry
    from vector_trading.connectors.credentials import env_field_overrides

    classes = _classes_by_id()
    names = {key: {spec.name for spec in cls.fields} for key, cls in classes.items()}
    # An account made before the sandbox connectors keeps its ``VT_CONNECTORS_<VENUE>_*``.
    for venue, sandbox in registry.LEGACY_SANDBOX.items():
        if sandbox in classes:
            names.setdefault(venue, set()).update(spec.name for spec in classes[sandbox].fields)
    return {
        connector_id: env_field_overrides(os.environ, connector_id, sorted(names[connector_id]))
        for connector_id in sorted(names)
    }


def _service(
    env: Env,
    clock: Callable[[], datetime] | None = None,
    actor: str | None = None,
    *,
    move_files: bool = True,
) -> "ConnectorService":
    """The service of the home, with the key and field overrides of the process environment.

    ``clock`` is passed by a caller that owns a second reader of time (the executor runtime), so
    the service's ``created_at``, the journal and the report agree (Spec 35 section 5). ``actor``
    is who the call is for, in the audit and the account trail (Spec 33 section 14.6): the
    command's own (``env.actor``) unless the caller names one, as ``export actions confirm`` does.
    ``move_files=False`` skips the account file move; only ``halt`` passes it, after the move
    refused (``_halt_while_move_pending``).
    """
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.connectors.service import ConnectorService, utc_now
    from vector_trading.services.alert_check import connector_alerts
    from vector_trading.services.alerts import AlertStore

    home = Path(env.settings.home)
    store = FileStore(home / "connectors", env=os.environ)
    # A gateway call whose HTTP caller left sends no order (CAP-05); a terminal passes None.
    gone = env.gone
    # The alerts of a halt and of a lost sign-in (Spec 30 section 14.5): the connector package
    # imports nothing outside itself, so the service is given the way to record them.
    on_alert = connector_alerts(AlertStore(env.settings.db_path, clock or utc_now))
    who = actor if actor is not None else env.actor
    if clock is None:
        return ConnectorService(
            home,
            store=store,
            overrides=_overrides(),
            abandoned=gone,
            on_alert=on_alert,
            actor=who,
            move_files=move_files,
        )
    return ConnectorService(
        home,
        store=store,
        clock=clock,
        overrides=_overrides(),
        abandoned=gone,
        on_alert=on_alert,
        actor=who,
        move_files=move_files,
    )


def _halt_while_move_pending(env: Env, target: str, reason: str, refused: Exception) -> Result:
    """``halt`` when building the service was refused by the account file move.

    The halt file is written under the account's own name (``account_files.account_stem``) from
    the key alone. When the account document can be read, the halt is recorded in the account
    trail and raises its alert as any halt does; when it cannot, the output says so. The output
    says that the move is pending and names its refusal.
    """
    from vector_trading.connectors import account_files
    from vector_trading.connectors.errors import ConnectorError
    from vector_trading.connectors.service import AccountRef, utc_now
    from vector_trading.services.bots.audit import format_audit_timestamp

    ref = AccountRef.parse(target)
    service = _service(env, move_files=False)
    notes = [f"the account file move is pending: {refused}"]
    account: dict[str, Any] | None = None
    try:
        service.halt(ref.key, reason)
    except ConnectorError as unread:
        at = format_audit_timestamp(utc_now())
        account_files.write_halt(service.root, ref.connector, ref.account, at, reason)
        notes.append(
            f"the account document of {ref.key} cannot be read ({unread}): the halt is not "
            "recorded in the account trail and raised no alert."
        )
    else:
        account = service.get_account(ref.key)
    result = _change("halt", ref.key, account=account, reason=reason or None)
    result.warnings.extend(notes)
    return result


def _cancelled() -> Exception:
    from vector_trading.errors import CancelledError

    return CancelledError(  # type: ignore[no-any-return]
        "cancelled. A submit or cancel cut short is recorded as ORDER_UNKNOWN in the order "
        "audit; reconcile with 'vth connectors orders' before retrying."
    )


def _run(
    env: Env,
    work: Callable[["ConnectorService"], Awaitable[T]],
    *,
    clock: Callable[[], datetime] | None = None,
    actor: str | None = None,
) -> T:
    """Run one service coroutine; the cancel token (Ctrl-C, ``VT_CANCEL_FILE``) stops it."""
    import asyncio  # not at module level: ``vth --help`` imports this module

    token = env.cancel

    async def main() -> T:
        async with _service(env, clock, actor) as service:
            task = asyncio.ensure_future(work(service))
            while True:
                done, _ = await asyncio.wait({task}, timeout=_CANCEL_POLL)
                if done:
                    return task.result()
                if token.cancelled:
                    task.cancel()
                    try:
                        # A call that finished before the cancel landed keeps its result.
                        return await task
                    except asyncio.CancelledError:
                        raise _cancelled() from None

    try:
        return asyncio.run(main())
    except asyncio.CancelledError:
        raise _cancelled() from None


# -- inputs ----------------------------------------------------------------------------------------


def _config_error(message: str, field: str, **details: Any) -> Exception:
    from vector_trading.connectors.errors import ConnectorConfigError

    return ConnectorConfigError(message, field=field, details=details or None)


def _can_prompt(env: Env) -> bool:
    """A prompt needs a person: a terminal on stdin and no gateway or piped input."""
    if env.call.capture or env.call.stdin is not None:
        return False
    stream = sys.stdin
    return stream is not None and stream.isatty()


@contextmanager
def _prompting(env: Env) -> Iterator[None]:
    """One Ctrl-C ends the prompts inside: the command is cancelled, exit code 4.

    ``vth`` answers the first Ctrl-C by setting the cancel token, and a read of the terminal goes on
    after such a handler. So the signal raises here, and ``vth``'s own handler is back afterwards.
    Ctrl-D, the end of the input, stays ``typer.Abort``.
    """
    from vector_trading.errors import CancelledError

    def interrupt(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    ours = threading.current_thread() is threading.main_thread()  # the only one that may set it
    before = signal.getsignal(signal.SIGINT)
    try:
        if ours:
            signal.signal(signal.SIGINT, interrupt)
        if env.cancel.cancelled:  # a Ctrl-C before the first prompt
            raise KeyboardInterrupt
        yield
    except (KeyboardInterrupt, typer.Abort) as exc:
        # Typer turns a Ctrl-C and the end of the input into the same Abort.
        if isinstance(exc, typer.Abort) and not isinstance(exc.__context__, KeyboardInterrupt):
            raise
        raise CancelledError("cancelled at the prompt; nothing typed there was used.") from None
    finally:
        if ours:
            signal.signal(signal.SIGINT, before)


def _parse_field_items(items: Sequence[str] | None) -> dict[str, str]:
    values: dict[str, str] = {}
    for item in items or []:
        name, sep, value = item.partition("=")
        name = name.strip()
        if not sep or not name:
            # The item is not echoed: it may be a secret typed without its name.
            raise _config_error(
                "--field must be written name=value, for example --field api_key=KEY.",
                "field",
            )
        values[name] = value
    return values


def _private_text(path: str, what: str, field: str) -> str:
    """The text of a file other users cannot read; the mode is read from the open file."""
    try:
        with open(path, encoding="utf-8") as handle:
            if os.name == "posix" and os.fstat(handle.fileno()).st_mode & 0o077:
                raise _config_error(
                    f"the {what} {path} can be read by other users. Run 'chmod 600 "
                    f"{path}' and retry.",
                    field,
                )
            return handle.read()
    except OSError:
        raise _config_error(f"cannot read the {what} {path}. Check the path.", field) from None
    except UnicodeDecodeError:
        # Dropped, not chained: the decode error quotes bytes of the file.
        raise _config_error(f"the {what} {path} is not UTF-8 text.", field) from None


def _read_fields_file(env: Env, path: str) -> dict[str, str]:
    """The JSON object of ``--fields-file``; a file must not be readable by other users."""
    if path == "-":
        origin = "stdin"
        text = env.stdin_text()
    else:
        c.local_file(path, "--fields-file", "PATH", "Pass the fields as - on standard input.")
        origin = path
        text = _private_text(path, "fields file", "fields_file")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Dropped, not chained: the decode error holds the document, which holds secrets.
        data = None
    if not isinstance(data, dict):
        raise _config_error(
            f'the fields file ({origin}) must be a JSON object such as {{"api_key": "..."}}.',
            "fields_file",
        )
    values: dict[str, str] = {}
    for name, value in data.items():
        if not isinstance(value, str):
            raise _config_error(f"field '{name}' in the fields file must be a string.", str(name))
        values[str(name)] = value
    return values


def _secret_names(cls: type["Connector"]) -> set[str]:
    names = {spec.name for spec in cls.fields if spec.secret}
    for step in cls.auth_steps:
        names.update(spec.name for spec in step.fields if spec.secret)
    return names


def _file_fields(env: Env, fields_file: str | None) -> dict[str, str]:
    """The ``--fields-file`` values (none without the option)."""
    return _read_fields_file(env, fields_file) if fields_file is not None else {}


def _env_file_fields(
    env: Env,
    path: str | None,
    connector_id: str,
    environment: str | None,
    fields_file: str | None,
) -> dict[str, str]:
    """The ``--fields-env-file`` values (none without the option): the demo connectors only.

    The connector, its class and its endpoint are checked before the file is touched: the id
    must be in the alias map, and ``demo_guard.require_demo_endpoint`` must accept the class the
    id resolves to in ``environment`` (the stored account's, or the add's) at its default URL.
    """
    from vector_trading.connectors import demo_guard
    from vector_trading.connectors.env_aliases import env_aliases, fields_from_env_text
    from vector_trading.connectors.errors import AccountHalted
    from vector_trading.connectors.registry import default_environment

    if path is None:
        return {}
    if fields_file is not None:
        raise _config_error("pass --fields-file or --fields-env-file, not both.", "fields_env_file")
    env_aliases(connector_id)
    chosen = default_environment(connector_id) if environment is None else _environment(environment)
    cls = _connector_class(connector_id, chosen)
    try:
        base_url = demo_guard.class_base_url(cls, chosen)
        demo_guard.require_demo_endpoint(connector_id, chosen, cls, base_url)
    except AccountHalted:
        host = demo_guard.DEMO_ENDPOINTS[connector_id]
        raise _config_error(
            f"--fields-env-file gives keys only to the {connector_id} connector of its plugin in "
            f"sandbox at https://{host}, and '{connector_id}' {chosen.value} does not resolve to "
            "it. Nothing was read.",
            "fields_env_file",
            reason="sandbox_endpoint",
        ) from None
    if path == "-":
        raise _config_error(
            "--fields-env-file takes a file path; for standard input use --fields-file -.",
            "fields_env_file",
        )
    c.local_file(path, "--fields-env-file", "PATH", "Pass the fields with --fields-file -.")
    text = _private_text(path, "env file", "fields_env_file")
    return fields_from_env_text(connector_id, text)


def _inputs(
    env: Env, cls: type["Connector"], items: Sequence[str] | None, from_file: dict[str, str]
) -> dict[str, str]:
    """``--fields-file`` values (``from_file``), then ``--field`` values on top."""
    values = dict(from_file)
    flagged = _parse_field_items(items)
    secret = _secret_names(cls)
    for name in sorted(flagged):
        if name in secret:
            env.notice(
                f"field '{name}' is secret and was passed with --field, so it is visible in the "
                "process list and the shell history; prefer --fields-file."
            )
    values.update(flagged)
    return values


def _prompt_field(spec: "FieldSpec") -> str:
    """Ask for one field on stderr until the value fits its options and pattern."""
    label = spec.label
    if spec.options:
        label = f"{label} ({'/'.join(spec.options)})"
    # An optional field takes an empty answer: it is then left out.
    default = spec.default if spec.default is not None or spec.required else ""
    while True:
        value = str(
            typer.prompt(
                label,
                default=default,
                hide_input=spec.secret,
                err=True,
                show_default=not spec.secret,
            )
        )
        if not value and not spec.required:
            return value
        if spec.options and value not in spec.options:
            typer.echo(f"{spec.name} must be one of {', '.join(spec.options)}.", err=True)
            continue
        if spec.pattern is not None and re.fullmatch(spec.pattern, value) is None:
            typer.echo(f"{spec.name} does not match the pattern {spec.pattern}.", err=True)
            continue
        return value


def _complete(
    env: Env,
    specs: Sequence["FieldSpec"],
    present: set[str],
    *,
    what: str,
    step: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Prompt for the required fields not in ``present``, or fail naming them on a pipe.

    At a terminal an optional one-time code is asked for too (DNSE ``passcode``): an empty answer
    leaves it out, which asks the venue to send one where the step allows it.
    """
    from vector_trading.connectors.models import FieldKind

    if _can_prompt(env):
        asked = [
            spec
            for spec in specs
            if spec.name not in present and (spec.required or spec.kind is FieldKind.OTP)
        ]
        with _prompting(env):
            answers = {spec.name: _prompt_field(spec) for spec in asked}
        return {name: value for name, value in answers.items() if value}
    missing = [spec for spec in specs if spec.required and spec.name not in present]
    if not missing:
        return {}
    names = [spec.name for spec in missing]
    details: dict[str, Any] = {"missing": names}
    if step is not None:
        details["step"] = dict(step)
    raise _config_error(
        f"{what} needs the field(s) {', '.join(names)}. Stdin is not a terminal, so nothing "
        "is prompted: pass them with --fields-file PATH (a 0600 JSON object) or "
        "--fields-file - on stdin.",
        names[0],
        **details,
    )


def _read_order(env: Env, value: str) -> Any:
    if value != "-":
        c.local_file(value, "--order", "FILE", "Pass the order as - on standard input.")
    try:
        text = env.stdin_text() if value == "-" else Path(value).read_text(encoding="utf-8")
    except OSError:
        raise _config_error(
            f"cannot read the order file {value}. Pass a JSON file or - for stdin.", "order"
        ) from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise _config_error(
            f"the order is not valid JSON (line {exc.lineno}, column {exc.colno}).", "order"
        ) from None


# -- text ------------------------------------------------------------------------------------------


def _expiry(value: str | None, now: datetime | None = None) -> str:
    """An expiry with its countdown: ``2026-11-24T10:05:00Z (in 4m 59s)``."""
    if not value:
        return "-"
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    left = int((at - (now or datetime.now(UTC))).total_seconds())
    if left <= 0:
        return f"{value} (expired)"
    return f"{value} (in {left // 60}m {left % 60:02d}s)"


def _fields_table(fields: Sequence[Mapping[str, Any]]) -> str:
    rows = [
        {
            "name": item["name"],
            "label": item.get("label"),
            "kind": item.get("kind"),
            "required": item.get("required"),
            "secret": item.get("secret"),
            "options": item.get("options") or None,
            "pattern": item.get("pattern"),
        }
        for item in fields
    ]
    return render.table(
        rows,
        [
            ("name", "Field", "l"),
            ("label", "Label", "l"),
            ("kind", "Kind", "l"),
            ("required", "Required", "l"),
            ("secret", "Secret", "l"),
            ("options", "Options", "l"),
            ("pattern", "Pattern", "l"),
        ],
    )


def _step_text(step: Mapping[str, Any]) -> str:
    """Any ``AuthStep`` descriptor, rendered from its fields only."""
    head = render.record(
        [
            ("step", f"{step['id']} ({step['kind']})"),
            ("title", step.get("title")),
            ("description", step.get("description") or None),
            ("hint", step.get("hint")),
            ("expires_at", _expiry(step.get("expires_at"))),
        ]
    )
    blocks = [head]
    if step.get("fields"):
        blocks.append("Fields\n" + _fields_table(step["fields"]))
    return render.join(*blocks)


def _account_text(view: Mapping[str, Any]) -> str:
    pending = view.get("pending")
    session = view.get("session") or {}
    head = render.record(
        [
            ("account", view["key"]),
            ("environment", view["environment"]),
            ("authenticated_at", view.get("authenticated_at")),
            ("session expires", _expiry(session.get("expires_at"))),
            (
                "pending step",
                None
                if not pending
                else f"{pending['step_id']}, expires {_expiry(pending.get('expires_at'))}",
            ),
            ("live_enabled", view.get("live_enabled")),
            ("max_order_value", view.get("max_order_value")),
            ("max_orders_per_day", view.get("max_orders_per_day")),
            ("max_notional_per_day", view.get("max_notional_per_day")),
            ("caps_currency", view.get("caps_currency")),
            ("halted", view.get("halted")),
        ]
    )
    fields = render.table(
        list(view.get("fields") or []),
        [
            ("name", "Field", "l"),
            ("present", "Present", "l"),
            ("secret", "Secret", "l"),
            ("required", "Required", "l"),
            ("fingerprint", "Fingerprint", "l"),
            ("source", "Source", "l"),
        ],
    )
    return render.join(head, "Fields\n" + fields)


def _legacy_check(connector: str, environment: str) -> dict[str, Any] | None:
    """The ``legacy`` row of ``doctor`` for an account made before the sandbox connectors.

    It is a note, not a fault: the account keeps working, so ``ok`` is true.
    """
    from vector_trading.connectors import registry

    if not registry.is_legacy_account(connector, _environment(environment)):
        return None
    sandbox = registry.LEGACY_SANDBOX[connector]
    return {
        "name": "legacy",
        "ok": True,
        "detail": "made before the sandbox connectors; add a new account on "
        f"{sandbox} when convenient",
        "fix": "",
    }


def _descriptor_text(item: Mapping[str, Any]) -> str:
    caps = item.get("capabilities") or {}
    head = render.record(
        [
            ("id", item["id"]),
            ("name", item.get("name")),
            ("kind", item.get("kind")),
            ("venue", item.get("venue")),
            ("installed", item.get("installed")),
            ("install", item.get("install")),
            *([("error", item["error"])] if item.get("error") else []),
            ("version", item.get("version")),
            ("description", item.get("description")),
            ("environments", caps.get("environments")),
            ("markets", caps.get("markets")),
            ("order types", caps.get("order_types")),
            ("time in force", caps.get("tifs")),
            ("instruments", caps.get("instrument_source")),
        ]
    )
    steps = render.table(
        [
            {
                "id": step["id"],
                "kind": step["kind"],
                "title": step.get("title"),
                "fields": [f["name"] for f in step.get("fields") or []] or None,
            }
            for step in item.get("auth_steps") or []
        ],
        [
            ("id", "Step", "l"),
            ("kind", "Kind", "l"),
            ("title", "Title", "l"),
            ("fields", "Fields", "l"),
        ],
    )
    details = [_step_text(step) for step in item.get("auth_steps") or [] if step.get("fields")]
    halves = item.get("halves") or []
    half_block = (
        "Halves\n"
        + render.table(
            list(halves),
            [
                ("environment", "Environment", "l"),
                ("side", "Side", "l"),
                ("module", "Module", "l"),
                ("version", "Version", "l"),
            ],
        )
        if halves
        else ""
    )
    return render.join(
        head,
        "Fields\n" + _fields_table(item.get("fields") or []),
        "Auth steps\n" + steps,
        half_block,
        *details,
    )


def _checks_table(checks: Sequence[Mapping[str, Any]]) -> str:
    return render.table(
        list(checks),
        [("name", "Check", "l"), ("ok", "OK", "l"), ("detail", "Detail", "l"), ("fix", "Fix", "l")],
    )


def _order_text(data: Mapping[str, Any]) -> str:
    request = data.get("request") or {}
    risk = data.get("risk") or {}
    head = render.record(
        [
            ("account", data.get("key")),
            ("environment", data.get("environment")),
            ("dry_run", data.get("dry_run")),
            ("would_submit", data.get("would_submit")),
            ("client_order_id", request.get("client_order_id")),
            ("order", f"{request.get('side')} {request.get('qty')} {request.get('symbol')}"),
            ("type", request.get("type")),
            ("limit_price", request.get("limit_price")),
            ("order value", risk.get("order_value")),
            ("cap", risk.get("cap")),
            ("currency", risk.get("currency")),
        ]
    )
    blocks = [head, "Live guard\n" + _checks_table(risk.get("checks") or [])]
    problems = data.get("problems") or []
    if problems:
        blocks.append(
            "Problems\n" + "\n".join(f"  - {p.get('field')}: {p.get('message')}" for p in problems)
        )
    ack = data.get("ack")
    if ack:
        blocks.append(
            "Acknowledgement\n"
            + render.record(
                [
                    ("venue_order_id", ack.get("venue_order_id")),
                    ("status", ack.get("status")),
                    ("submitted_at", ack.get("submitted_at")),
                    ("duplicate", ack.get("duplicate")),
                    ("warnings", ack.get("warnings") or None),
                ]
            )
        )
    elif data.get("dry_run"):
        blocks.append("Dry run: nothing was sent. Add --live to send the order.")
    return render.join(*blocks)


def _order_states_table(rows: Sequence[Mapping[str, Any]]) -> str:
    return render.table(
        list(rows),
        [
            ("client_order_id", "Client id", "l"),
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("type", "Type", "l"),
            ("qty", "Qty", "r"),
            ("filled_qty", "Filled", "r"),
            ("limit_price", "Limit", "r"),
            ("status", "Status", "l"),
            ("updated_at", "Updated", "l"),
        ],
    )


def _history_table(rows: Sequence[Mapping[str, Any]]) -> str:
    flat = [
        {
            "at": row.get("at"),
            "action": row.get("action"),
            "client_order_id": row.get("client_order_id"),
            "dry_run": row.get("dry_run"),
            "sent": row.get("sent"),
            "outcome": (row.get("error") or {}).get("code")
            or (row.get("result") or {}).get("status")
            or ("ok" if row.get("result") is not None else None),
        }
        for row in rows
    ]
    return render.table(
        flat,
        [
            ("at", "At", "l"),
            ("action", "Action", "l"),
            ("client_order_id", "Client id", "l"),
            ("dry_run", "Dry run", "l"),
            ("sent", "Sent", "l"),
            ("outcome", "Outcome", "l"),
        ],
    )


def _unknown_table(rows: Sequence[Mapping[str, Any]]) -> str:
    return render.table(
        list(rows),
        [
            ("at", "At", "l"),
            ("client_order_id", "Client id", "l"),
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("type", "Type", "l"),
            ("qty", "Qty", "r"),
            ("limit_price", "Limit", "r"),
            ("state", "State", "l"),
        ],
    )


async def _order_files(
    home: Path, ref: "AccountRef", service: "ConnectorService"
) -> dict[str, Any]:
    """The order audit of one account, the orders that vth handed over and whose result it never
    learned, and what to know about them. It reads three local files; on a proved demo account it
    also asks the venue what became of such an order (``live_settle.look_up``)."""
    from vector_trading.connectors import trail
    from vector_trading.connectors.errors import ConnectorError
    from vector_trading.connectors.send_journal import reservations
    from vector_trading.connectors.service import utc_now
    from vector_trading.services.live_journal import Journal, of_a_session
    from vector_trading.services.live_settle import look_up, looks_up

    notes = []
    missing = "so an order whose result vth never learned may be missing here."
    journal = service.send_journal(ref.key)
    sends: dict[str, Any] = {}
    readable = True
    # Before the audit: an order that ends between the two reads has its row then.
    try:
        sends = journal.read()
    except (ConnectorError, RecursionError) as exc:  # brackets nested without end are damage too
        readable = False
        why = str(exc) if isinstance(exc, ConnectorError) else "It holds no journal line."
        notes.append(f"The send journal could not be read, {missing} {why}")
    history = service.audit(ref.key).read()
    if readable and reservations({}, history) and not journal.path.exists():
        notes.append(
            f"The send journal could not be read: there is no {journal.path.name}, {missing}"
        )

    settled: dict[str, dict[str, Any]] = {}
    unknown = trail.unknown_orders(sends, history, settled)
    if unknown:
        try:
            settled = Journal(home, ref).settled()
            if readable:
                answers = await look_up(service, home, ref.key, utc_now)
                settled = {**answers, **Journal(home, ref).settled()}
        except (ConnectorError, RecursionError) as exc:
            notes.append(f"What a live session settled could not be read. {exc}")
        unknown = trail.unknown_orders(sends, history, settled)
    left = [row["client_order_id"] for row in unknown if row["state"] == trail.RESULT_UNKNOWN]
    if left and not looks_up(service, ref.key):
        notes.append(
            f"{trail.RESULT_UNKNOWN}: vth handed the order to the venue and wrote no answer; it "
            "ended before, or still waits for it. Look at the open orders above and at "
            f"'vth connectors fills {ref.key}'. A live session asks the venue itself when it runs "
            f"again: 'vth live status {ref.key}' shows it, and the result is then listed here."
        )
    elif left:
        notes.append(
            f"{trail.RESULT_UNKNOWN}: vth handed the order to the venue and has no answer, so the "
            "order counts as sent and vth does not send it again. This command asks the venue for "
            "it, by reading only, from 90 seconds to 24 hours after the order was sent, the 5 "
            "newest orders in each call. Look at the open orders above and at "
            f"'vth connectors fills {ref.key}' too."
        )
        if any(of_a_session(ref, order_id) for order_id in left):
            notes.append(
                "An order of 'vth live start' is settled by its session when it runs again: "
                f"'vth live status {ref.key}' shows it. For an order of 'vth live run', look at "
                "the venue's own order list; vth will not send it again."
            )
    return {"history": history, "unknown": unknown, "notes": notes}


def _with_strategy(env: Env, views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each account's ``strategy``: the version it runs and the one that waits for its bar
    (Spec 40 section 11.1), each ``NAME@V`` or ``None``. A change that takes the version away
    (an unassign) has no ``NAME@V`` and shows as ``None``."""
    from vector_trading.services.strategies import db

    def name(row: Mapping[str, Any] | None) -> str | None:
        return (
            None
            if row is None or row["strategy"] is None
            else f"{row['strategy']}@{row['version']}"
        )

    at = db.stamp(db.now())
    with db.connect(env.settings) as conn:
        for view in views:
            state = db.assigned(conn, view["key"], at)
            view["strategy"] = {"active": name(state["active"]), "pending": name(state["pending"])}
    return views


def _with_health(env: Env, views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each account's ``health``: what its last ``connectors doctor`` found (UX11-15)."""
    from vector_trading.services import connector_health

    root = Path(env.settings.home) / "connectors"
    for view in views:
        kept = connector_health.read(root, view["key"], view["created_at"])
        view["health"] = connector_health.row(kept)
    return views


def _keep_health(env: Env, view: Mapping[str, Any], checks: Sequence[Mapping[str, Any]]) -> None:
    """Keep the verdict of a doctor run; a record that cannot be written changes no answer."""
    from vector_trading.connectors.service import utc_now
    from vector_trading.services import connector_health

    root = Path(env.settings.home) / "connectors"
    try:
        connector_health.record(root, view["key"], view["created_at"], utc_now(), checks)
    except OSError as exc:
        env.notice(f"the health of {view['key']} was not kept: {type(exc).__name__}.")


def _strategy_text(strategy: Mapping[str, Any]) -> str:
    shown = strategy["active"] or "-"
    return shown if strategy["pending"] is None else f"{shown} -> {strategy['pending']}"


def _unavailable_text(views: Sequence[Mapping[str, Any]]) -> str:
    """The accounts whose plugin was removed, each with its reason; empty when there is none."""
    rows = [{"key": v["key"], **v["unavailable"]} for v in views if v["unavailable"]]
    if not rows:
        return ""
    columns = [("key", "Account", "l"), ("plugin", "Plugin", "l"), ("reason", "Reason", "l")]
    return "Not available\n" + render.table(rows, columns)


def _change(
    action: str,
    key: str,
    *,
    account: Mapping[str, Any] | None = None,
    removed: bool = False,
    canceled: bool = False,
    client_order_id: str | None = None,
    reason: str | None = None,
) -> Result:
    data = {
        "action": action,
        "key": key,
        "account": None if account is None else dict(account),
        "removed": removed,
        "canceled": canceled,
        "client_order_id": client_order_id,
        "reason": reason,
    }

    def text() -> str:
        line = f"{action}: {key}"
        if client_order_id:
            line += f" order {client_order_id}"
        if reason:
            line += f" ({reason})"
        return render.join(line, _account_text(account) if account else "")

    return Result("vt.connectors.change.v1", data, text)


# -- commands --------------------------------------------------------------------------------------


def add(app: typer.Typer) -> None:
    # Both import this module.
    from vector_trading.cli.commands import connectors_test, connectors_venues

    app.add_typer(connectors_app, name="connectors")

    @cmd(connectors_app, "list", "vt.connectors.list.v1", group="connectors")
    def connectors_list(env: Env) -> Result:
        """List the connectors with their kind, fields, auth steps, capabilities and owner."""
        from vector_trading.connectors.registry import describe_all
        from vector_trading.connectors.venues import venue_rows
        from vector_trading.services.connector_venues import with_owners

        items = with_owners(describe_all())
        lost = [item for item in items if item.get("error")]

        def text() -> str:
            rows = [
                {
                    "id": item["id"],
                    "name": item["name"],
                    "kind": item["kind"],
                    "venue": item["venue"],
                    "installed": item["installed"],
                    "version": item["version"],
                    "environments": item["capabilities"]["environments"],
                    "steps": [step["id"] for step in item["auth_steps"]],
                }
                for item in items
                if not item.get("error")
            ]
            table = render.table(
                rows,
                [
                    ("id", "Id", "l"),
                    ("name", "Name", "l"),
                    ("kind", "Kind", "l"),
                    ("venue", "Venue", "l"),
                    ("installed", "Installed", "l"),
                    ("version", "Version", "l"),
                    ("environments", "Environments", "l"),
                    ("steps", "Auth steps", "l"),
                ],
            )
            broken = [f"  {item['name']}: {item['error']}" for item in lost]
            return render.join(table, "\n".join(["Plugins not loaded:", *broken]) if lost else "")

        return Result("vt.connectors.list.v1", {"connectors": items, "venues": venue_rows()}, text)

    @cmd(connectors_app, "show", "vt.connectors.show.v1", group="connectors")
    def connectors_show(
        env: Env, connector_id: Annotated[str, typer.Argument(help="The connector id.")]
    ) -> Result:
        """Show one connector: its fields, auth steps, capabilities and halves."""
        from vector_trading.connectors.errors import ConnectorNotFound
        from vector_trading.connectors.registry import describe_all

        rows = {item["id"]: item for item in describe_all()}
        item = rows.get(connector_id)
        if item is None:
            raise ConnectorNotFound(connector_id, tuple(rows))
        return Result("vt.connectors.show.v1", item, lambda: _descriptor_text(item))

    @cmd(connectors_app, "add", "vt.connectors.change.v1", group="connectors")
    def connectors_add(
        env: Env,
        connector_id: Annotated[str, typer.Argument(help="The connector id.")],
        account: Annotated[str, typer.Option("--account", help="The account name.")],
        environment: Annotated[
            str | None,
            typer.Option(
                "--env",
                help="sandbox or live. Optional: the account takes its connector's environment "
                "(<venue>-sandbox is test money, <venue> is real money), and a value must "
                "equal it.",
            ),
        ] = None,
        field: FieldOpt = None,
        fields_file: FieldsFile = None,
        fields_env_file: FieldsEnvFile = None,
        caps_currency: Annotated[
            str | None,
            typer.Option(
                "--caps-currency",
                help="The currency the caps are amounts in, such as USDT or VND. No real order "
                "is sent until it is set; enable sets it too.",
            ),
        ] = None,
        verify: Annotated[
            bool,
            typer.Option(
                "--verify",
                help="Sign in first; the account is saved only once the venue accepts it.",
            ),
        ] = False,
    ) -> Result:
        """Add an account; secrets come from --fields-file, never a prompt on a pipe."""
        from vector_trading.connectors.registry import default_environment

        from_file = _file_fields(env, fields_file)
        from_file.update(
            _env_file_fields(env, fields_env_file, connector_id, environment, fields_file)
        )
        chosen = (
            default_environment(connector_id) if environment is None else _environment(environment)
        )
        cls = _connector_class(connector_id, chosen)
        values = _inputs(env, cls, field, from_file)
        from_env = _overrides().get(connector_id, {})
        present = {name for name, value in {**from_env, **values}.items() if value}
        values.update(_complete(env, cls.fields, present, what=f"connector '{connector_id}'"))
        target = f"{connector_id}:{account}"
        if verify:
            return connectors_test.verified_add(env, target, chosen, values, caps_currency)
        service = _service(env)
        view = service.add_account(
            target, environment=chosen, fields=values, caps_currency=caps_currency
        )
        return _change("add", view["key"], account=view)

    @cmd(connectors_app, "accounts", "vt.connectors.accounts.v1", group="connectors")
    def connectors_accounts(env: Env) -> Result:
        """List the accounts of this home (no field value is ever shown); an account whose plugin
        was removed is listed as not available, with the plugin to install."""
        views = _with_health(env, _with_strategy(env, _service(env).accounts()))

        def text() -> str:
            rows = [
                {
                    "key": view["key"],
                    "environment": view["environment"],
                    "available": view["unavailable"] is None,
                    "strategy": _strategy_text(view["strategy"]),
                    "authenticated": view["authenticated_at"] is not None,
                    "pending": (view.get("pending") or {}).get("step_id"),
                    "live_enabled": view["live_enabled"],
                    "max_order_value": view["max_order_value"],
                    "caps_currency": view.get("caps_currency"),
                    "halted": view["halted"],
                    "health": view["health"]["state"],
                }
                for view in views
            ]
            table = render.table(
                rows,
                [
                    ("key", "Account", "l"),
                    ("environment", "Env", "l"),
                    ("available", "Available", "l"),
                    ("strategy", "Strategy", "l"),
                    ("authenticated", "Authenticated", "l"),
                    ("pending", "Pending step", "l"),
                    ("live_enabled", "Live enabled", "l"),
                    ("max_order_value", "Cap", "r"),
                    ("caps_currency", "Currency", "l"),
                    ("halted", "Halted", "l"),
                    ("health", "Health", "l"),
                ],
            )
            return render.join(table, _unavailable_text(views))

        return Result("vt.connectors.accounts.v1", {"accounts": views}, text)

    @cmd(connectors_app, "auth", "vt.connectors.auth.v1", group="connectors", stream=True)
    def connectors_auth(
        env: Env,
        target: Target,
        field: FieldOpt = None,
        fields_file: FieldsFile = None,
        fields_env_file: FieldsEnvFile = None,
        resend: Annotated[
            bool,
            typer.Option(
                "--resend",
                help="Ask the venue for a new code where the pending step allows it.",
            ),
        ] = False,
    ) -> Result:
        """Complete the pending auth step and print the next one (none once authenticated).

        Exits 6 while a step still waits for a person, such as a one-time code."""
        from vector_trading.connectors.service import AccountRef

        from_file = _file_fields(env, fields_file)
        ref = AccountRef.parse(target)
        service = _service(env)
        view = service.get_account(ref.key)
        cls = _account_class(ref.connector, _environment(str(view["environment"])))
        from_file.update(
            _env_file_fields(
                env, fields_env_file, ref.connector, str(view["environment"]), fields_file
            )
        )
        step = None if resend else _step_to_complete(cls, view)
        not_credentials = step is not None and step.kind.value != "credentials"
        if fields_env_file is not None and (resend or not_credentials):
            waiting = "a new code" if step is None else f"step '{step.id}'"
            raise _config_error(
                f"--fields-env-file gives the API key and secret of the credentials step, and "
                f"'{ref.key}' waits for {waiting}. Run 'vth connectors auth {ref.key}' without "
                "it and type the code at the prompt.",
                "fields_env_file",
            )
        inputs = _inputs(env, cls, field, from_file)
        run = os.environ.get("VT_RUN_ID", "").strip()
        unanswered = not inputs and not resend and not _can_prompt(env)
        # A scheduled run has nobody to answer: it starts the sign-in, or finds it waiting.
        scheduled = bool(run) and unanswered
        # Without a schedule a step that needs no answer goes on; one that needs one still waits.
        needs_answer = step is not None and any(spec.required for spec in step.fields)
        waits = unanswered and not_credentials and (scheduled or needs_answer)
        left = step if waits else None
        if step is not None and left is None:
            present = set(inputs)
            if step.kind.value == "credentials":
                present |= {row["name"] for row in view["fields"] if row["present"]}
            inputs.update(
                _complete(
                    env,
                    step.fields,
                    present,
                    what=f"auth step '{step.id}' of '{ref.key}'",
                    step=step.to_dict(),
                )
            )
        if left is not None:
            result = _still_waiting(ref.key, left, view)
        elif resend:
            result = connectors_test.resend(env, ref.key, cls, view, inputs)
        elif scheduled:
            result = _start_again(env, ref.key)
        else:
            result = _auth(env, ref.key, inputs)
        # At a terminal, keep going through the challenge steps the venue sends back.
        while result["step"] is not None and _can_prompt(env):
            nxt = result["step"]
            typer.echo(_step_text(nxt), err=True)
            specs = _step_specs(cls, nxt["id"])
            answers = _complete(env, specs, set(), what=f"auth step '{nxt['id']}'")
            if not answers:
                break
            result = _auth(env, ref.key, answers)
        if result["step"] is not None:
            env.event("step", key=ref.key, step=result["step"])
            if run:
                _alert_code_needed(env, ref.key, str(view["environment"]), cls, result, run)

        def text() -> str:
            if result["authenticated"]:
                head = f"{ref.key}: authenticated."
            elif result["step"] is not None:
                head = f"{ref.key}: next step. Run 'vth connectors auth {ref.key}' with its fields."
            else:
                head = f"{ref.key}: not authenticated."
            blocks = [head]
            if result["step"] is not None:
                blocks.append(_step_text(result["step"]))
            blocks.append(_account_text(result["account"]))
            return render.join(*blocks)

        code = EXIT_OK if result["step"] is None else EXIT_CODE_NEEDED
        return Result("vt.connectors.auth.v1", result, text, exit_code=code)

    @cmd(connectors_app, "enable", "vt.connectors.change.v1", group="connectors")
    def connectors_enable(
        env: Env,
        target: Target,
        max_order_value: Annotated[
            str | None,
            typer.Option("--max-order-value", help="The largest value of one order (required)."),
        ] = None,
        max_orders_per_day: Annotated[
            int | None, typer.Option("--max-orders-per-day", help="Orders sent per UTC day.")
        ] = None,
        max_notional_per_day: Annotated[
            str | None,
            typer.Option("--max-notional-per-day", help="Summed order value per UTC day."),
        ] = None,
        caps_currency: Annotated[
            str | None,
            typer.Option(
                "--caps-currency",
                help="The currency of the caps (required), such as USDT or VND. Only symbols "
                "quoted in it are sent; nothing is converted.",
            ),
        ] = None,
        live: Annotated[
            bool, typer.Option("--live", help="Required for a LIVE account: real money.")
        ] = False,
        understood: Annotated[
            bool,
            typer.Option(
                "--i-understand-live-risk", help="Required for a LIVE account: real money."
            ),
        ] = False,
    ) -> Result:
        """Allow real submits up to --max-order-value in --caps-currency (C7)."""
        service = _service(env)
        current = service.get_account(target)
        service.refuse_enable(target)
        if max_order_value is None:
            raise _config_error(
                f"enabling '{current['key']}' needs --max-order-value N, the cap of one order.",
                "max_order_value",
            )
        if caps_currency is None:
            raise _config_error(
                f"enabling '{current['key']}' needs --caps-currency C, the currency the caps are "
                "amounts in (for example USDT or VND).",
                "caps_currency",
            )
        if current["environment"] == "LIVE" and not (live and understood):
            raise _config_error(
                f"'{current['key']}' is a LIVE account: enabling it lets orders move real money. "
                "Pass --live --i-understand-live-risk with --max-order-value N.",
                "live_enabled",
            )
        view = service.enable_live(
            target,
            max_order_value=max_order_value,
            max_orders_per_day=max_orders_per_day,
            max_notional_per_day=max_notional_per_day,
            caps_currency=caps_currency,
        )
        return _change("enable", view["key"], account=view)

    @cmd(connectors_app, "disable", "vt.connectors.change.v1", group="connectors")
    def connectors_disable(env: Env, target: Target) -> Result:
        """Clear live_enabled; the caps stay. A Binance or DNSE demo account with a cap still
        sends: use halt to stop it."""
        view = _service(env).disable(target)
        return _change("disable", view["key"], account=view)

    @cmd(connectors_app, "halt", "vt.connectors.change.v1", group="connectors")
    def connectors_halt(
        env: Env,
        target: Target,
        reason: Annotated[str, typer.Option("--reason", help="Why; kept in the halt file.")] = "",
    ) -> Result:
        """Write the halt file: every submit is refused until resume (cancel still works)."""
        from vector_trading.connectors.account_files import MoveRefused

        try:  # only halt goes on when the account file move is refused
            service = _service(env)
        except MoveRefused as refused:
            return _halt_while_move_pending(env, target, reason, refused)
        done = service.halt(target, reason)
        return _change(
            "halt", done["key"], account=service.get_account(target), reason=reason or None
        )

    @cmd(connectors_app, "resume", "vt.connectors.change.v1", group="connectors")
    def connectors_resume(env: Env, target: Target) -> Result:
        """Remove the halt file."""
        service = _service(env)
        done = service.resume(target)
        return _change("resume", done["key"], account=service.get_account(target))

    @cmd(connectors_app, "remove", "vt.connectors.change.v1", group="connectors")
    def connectors_remove(
        env: Env,
        target: Target,
        yes: Annotated[bool, typer.Option("--yes", help="Remove without a prompt.")] = False,
    ) -> Result:
        """Delete an account's credentials; its order audit and halt file stay. Works without
        the account's plugin and calls no venue."""
        if not yes:
            if not _can_prompt(env):
                raise _config_error(f"pass --yes to remove '{target}' without a prompt.", "yes")
            with _prompting(env):
                sure = typer.confirm(f"Remove the credentials of {target}?", err=True)
            if not sure:
                from vector_trading.errors import CancelledError

                raise CancelledError("nothing was removed.")
        done = _run(env, lambda s: s.remove_account(target))
        return _change("remove", done["key"], removed=bool(done["removed"]))

    @cmd(connectors_app, "doctor", "vt.connectors.doctor.v1", group="connectors", stream=True)
    def connectors_doctor(env: Env, target: Target) -> Result:
        """Check fields, session, the venue's own checks, the halt file and the live guard."""
        from vector_trading.connectors.service import AccountRef

        ref = AccountRef.parse(target)
        key = ref.key
        checks = _run(env, lambda s: s.doctor(key))
        view = _service(env).get_account(key)
        legacy = _legacy_check(ref.connector, str(view["environment"]))
        if legacy is not None:
            checks.insert(1, legacy)
        for done, item in enumerate(checks, start=1):
            env.event("check", done=done, total=len(checks), check=item["name"], ok=item["ok"])
        _keep_health(env, view, checks)
        ok = all(item["ok"] for item in checks)
        data = {"key": key, "ok": ok, "checks": checks}
        verdict = "all checks pass" if ok else "a check failed; see Fix"
        result = Result(
            "vt.connectors.doctor.v1",
            data,
            lambda: render.join(f"{key}: {verdict}", _checks_table(checks)),
        )
        if not ok:
            result.exit_code = EXIT_CHECK
        return result

    @cmd(connectors_app, "account", "vt.connectors.account.v1", group="connectors")
    def connectors_account(
        env: Env,
        target: Target,
        day: Annotated[
            bool,
            typer.Option("--day", help="Add the profit and loss of the trading day (reads fills)."),
        ] = False,
    ) -> Result:
        """Cash, equity, buying power, positions and unrealized profit at the venue."""
        from vector_trading.connectors.service import AccountRef, utc_now
        from vector_trading.services.connector_figures import read_account

        key = AccountRef.parse(target).key
        snapshot = _run(env, lambda s: read_account(s, key, utc_now, day=day))
        data = {"key": key, **snapshot}

        def why(row: Mapping[str, Any], name: str) -> str:
            """A figure, or a dash and the reason it is not known."""
            return row[name] if row[name] is not None else f"- ({row['unknown'][name]})"

        def text() -> str:
            totals = snapshot["totals"]
            head = render.record(
                [
                    ("account", key),
                    ("environment", snapshot.get("environment")),
                    ("currency", snapshot.get("currency")),
                    ("cash", snapshot.get("cash")),
                    ("equity", snapshot.get("equity")),
                    ("buying_power", snapshot.get("buying_power")),
                    ("notional", why(totals, "notional")),
                    ("unrealized_pnl", why(totals, "unrealized_pnl")),
                    ("at", snapshot.get("at")),
                ]
            )
            positions = render.table(
                [
                    {**row, "unrealized_pnl": why(row, "unrealized_pnl")}
                    for row in snapshot["positions"]
                ],
                [
                    ("symbol", "Symbol", "l"),
                    ("qty", "Qty", "r"),
                    ("avg_price", "Avg price", "r"),
                    ("market_price", "Price", "r"),
                    ("market_value", "Value", "r"),
                    ("unrealized_pnl", "Unrealized", "r"),
                ],
            )
            blocks = [head, "Positions\n" + positions]
            if day:
                figures = ("realized_pnl", "fees", "total_pnl")
                today = snapshot["day"]
                blocks.append(
                    render.record(
                        [
                            ("day", f"{today['date']} {today['timezone']}"),
                            *((name, why(today, name)) for name in figures),
                            ("fees_included", today["fees_included"]),
                            ("read_through", today["read_through"]),
                        ]
                    )
                )
                blocks.append(
                    render.table(
                        [
                            {"symbol": row["symbol"], **{name: why(row, name) for name in figures}}
                            for row in today["symbols"]
                        ],
                        [
                            ("symbol", "Symbol", "l"),
                            ("realized_pnl", "Realized", "r"),
                            ("fees", "Fees", "r"),
                            ("total_pnl", "Day total", "r"),
                        ],
                    )
                )
            return render.join(*blocks)

        return Result("vt.connectors.account.v1", data, text)

    @cmd(connectors_app, "instruments", "vt.connectors.instruments.v1", group="connectors")
    def connectors_instruments(
        env: Env,
        target: Annotated[
            str,
            typer.Argument(
                help="<connector> for a static instrument list, else <connector>:<account>."
            ),
        ],
        search: Annotated[
            str | None,
            typer.Option("--search", help="Keep symbols whose symbol, base or quote has TEXT."),
        ] = None,
    ) -> Result:
        """List instruments and their constraints; a static source needs no account."""
        listed = _run(env, lambda s: s.instruments(target))
        if search:
            needle = search.casefold()
            listed = [
                item
                for item in listed
                if any(
                    needle in str(item.get(k, "")).casefold() for k in ("symbol", "base", "quote")
                )
            ]
        connector, _, account = target.partition(":")
        data = {"connector": connector, "account": account or None, "instruments": listed}
        return Result(
            "vt.connectors.instruments.v1",
            data,
            lambda: render.table(
                listed,
                [
                    ("symbol", "Symbol", "l"),
                    ("market", "Market", "l"),
                    ("tick_size", "Tick", "r"),
                    ("step_size", "Step", "r"),
                    ("min_qty", "Min qty", "r"),
                    ("max_qty", "Max qty", "r"),
                    ("min_notional", "Min notional", "r"),
                ],
            ),
        )

    @cmd(connectors_app, "submit", "vt.connectors.order.v1", group="connectors")
    def connectors_submit(
        env: Env,
        target: Target,
        order: Annotated[
            str,
            typer.Option(
                "--order",
                help="The order as a JSON file (on your own terminal only), or - for stdin.",
            ),
        ],
        live: Annotated[
            bool,
            typer.Option("--live", help="Send the order. Without it the call is a dry run."),
        ] = False,
        reference_price: Annotated[
            str | None,
            typer.Option(
                "--reference-price",
                help=(
                    "A floor on the value of a MARKET order: it can raise the value the service "
                    "reads at the venue touch, never lower it."
                ),
            ),
        ] = None,
    ) -> Result:
        """Check the live guard and, only with --live, send the order (dry run by default)."""
        request = _read_order(env, order)
        outcome = _run(
            env,
            lambda s: s.submit(target, request, dry_run=not live, reference_price=reference_price),
        )
        if not live:
            from vector_trading.services.execution.profile_choice import single_order_checks

            outcome["risk"]["checks"] += single_order_checks(env.settings, outcome["key"])
        ack = outcome.get("ack")
        data = {**outcome, "ack": ack, "duplicate": bool(ack and ack.get("duplicate"))}
        return Result("vt.connectors.order.v1", data, lambda: _order_text(data))

    @cmd(connectors_app, "cancel", "vt.connectors.change.v1", group="connectors")
    def connectors_cancel(
        env: Env,
        target: Target,
        client_order_id: Annotated[
            str, typer.Option("--client-order-id", help="The id the order was sent with.")
        ],
    ) -> Result:
        """Cancel one open order; allowed while the account is halted."""
        done = _run(env, lambda s: s.cancel(target, client_order_id))
        return _change(
            "cancel",
            done["key"],
            canceled=bool(done["canceled"]),
            client_order_id=done["client_order_id"],
        )

    @cmd(connectors_app, "orders", "vt.connectors.orders.v1", group="connectors")
    def connectors_orders(
        env: Env,
        target: Target,
        open_only: Annotated[
            bool, typer.Option("--open", help="Only the orders still open at the venue.")
        ] = False,
    ) -> Result:
        """Open orders at the venue and, without --open, this account's order audit and each order
        whose result vth never learned. On a demo account it asks the venue what became of it."""
        from vector_trading.connectors.service import AccountRef

        ref = AccountRef.parse(target)
        key = ref.key

        async def read(service: "ConnectorService") -> dict[str, Any]:
            listed = await service.open_orders(key)
            found: dict[str, Any] = {"history": [], "unknown": [], "notes": []}
            if not open_only:
                found = await _order_files(Path(env.settings.home), ref, service)
            return {"key": key, "open_orders": listed, **found}

        data = _run(env, read)

        def text() -> str:
            blocks = [f"{key}", "Open orders\n" + _order_states_table(data["open_orders"])]
            if not open_only:
                blocks.append("Order audit\n" + _history_table(data["history"]))
            if data["unknown"]:
                blocks.append(f"Result unknown\n{_unknown_table(data['unknown'])}")
            return render.join(*blocks, *data["notes"])

        return Result("vt.connectors.orders.v1", data, text)

    @cmd(connectors_app, "log", "vt.connectors.log.v1", group="connectors")
    def connectors_log(
        env: Env,
        target: Target,
        limit: Annotated[
            int, typer.Option("--limit", help="At most N items, 1 to 500 (100), newest first.")
        ] = 100,
    ) -> Result:
        """The account's orders and events in one log, newest first: who did what, and when."""
        from vector_trading.connectors import trail
        from vector_trading.connectors.service import AccountRef

        ref = AccountRef.parse(target)
        root = Path(env.settings.home) / "connectors"
        data = trail.read_log(root, ref.connector, ref.account, limit)
        columns = [
            ("at", "At", "l"),
            ("kind", "Kind", "l"),
            ("actor", "Actor", "l"),
            ("client_order_id", "Client id", "l"),
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("order_value", "Value", "r"),
            ("currency", "Currency", "l"),
            ("price_source", "Price", "l"),
            ("error", "Error", "l"),
            ("reason", "Reason", "l"),
        ]

        def text() -> str:
            shown = f"{len(data['items'])} of {data['total']}"
            return render.join(data["key"], render.table(data["items"], columns), shown)

        return Result("vt.connectors.log.v1", data, text)

    @cmd(connectors_app, "fills", "vt.connectors.fills.v1", group="connectors")
    def connectors_fills(
        env: Env,
        target: Target,
        since: Annotated[
            str | None,
            typer.Option("--since", help="The cursor of the previous page (resume token)."),
        ] = None,
    ) -> Result:
        """The next page of fills after --since; pass the returned cursor to continue."""
        from vector_trading.connectors.service import AccountRef

        key = AccountRef.parse(target).key
        page = _run(env, lambda s: s.fills(key, since))
        data = {"key": key, **page}

        def text() -> str:
            from_order = any(row.get("source") for row in page["fills"])
            shown = [
                {
                    **row,
                    "source": row.get("source") or "execution",
                    **{name: row[name] or "unknown" for name in ("price", "fee")},
                }
                for row in page["fills"]
            ]
            fills = render.table(
                shown,
                [
                    ("at", "At", "l"),
                    ("client_order_id", "Client id", "l"),
                    ("symbol", "Symbol", "l"),
                    ("side", "Side", "l"),
                    ("qty", "Qty", "r"),
                    ("price", "Price", "r"),
                    ("fee", "Fee", "r"),
                    *([("source", "Source", "l")] if from_order else []),
                ],
            )
            notes = []
            if from_order:
                notes.append(
                    "Source order: the venue lists no executions, so the fill is taken from the "
                    "order itself: its filled quantity at its average price."
                )
            if any(row["price"] is None for row in page["fills"]):
                notes.append("Price unknown: the venue gave no price for that fill.")
            return render.join(fills, *notes, f"cursor  {render.cell(page['cursor'])}")

        return Result("vt.connectors.fills.v1", data, text)

    @cmd(connectors_app, "watch", "vt.connectors.watch.v1", group="connectors", stream=True)
    def connectors_watch(env: Env, target: Target) -> Result:
        """Follow an account until stopped: its connection, and which part changed (reads only)."""
        from vector_trading.connectors.service import AccountRef
        from vector_trading.connectors.stream import WatchState, WatchUpdate, watch_event
        from vector_trading.errors import CancelledError

        data = {"key": AccountRef.parse(target).key, "state": WatchState.CONNECTING.value}

        def tell(update: WatchUpdate) -> None:
            data["state"] = update.state.value
            event = watch_event(update)
            if event is None:
                return
            name, fields = event
            try:
                if env.mode != "text":
                    env.event(name, **fields)
                elif name == "changed":
                    typer.echo(f"{name}  {', '.join(fields['parts'])}")
                else:
                    again = fields.get("retry_in")
                    tail = "" if again is None else f"  again in {again:.0f} s"
                    typer.echo(f"{name}    {fields['state']}{tail}")
            except OSError:  # the reader of the output left
                env.cancel.cancel()

        try:
            _run(env, lambda s: s.watch(data["key"], tell))
        except CancelledError:
            raise CancelledError("the watch was stopped.") from None
        return Result("vt.connectors.watch.v1", data)

    connectors_venues.add(connectors_app)
    connectors_test.add(connectors_app)


def _auth(env: Env, key: str, inputs: Mapping[str, str]) -> dict[str, Any]:
    return _run(env, lambda service: service.auth(key, inputs))


def _still_waiting(key: str, step: "AuthStep", view: Mapping[str, Any]) -> dict[str, Any]:
    """The answer when nobody is there to complete the waiting step: no venue call, no new code."""
    expires = view["pending"]["expires_at"]
    shown = replace(step, expires_at=datetime.fromisoformat(expires) if expires else None)
    return {"key": key, "authenticated": False, "step": shown.to_dict(), "account": dict(view)}


def _start_again(env: Env, key: str) -> dict[str, Any]:
    """The sign-in of a scheduled run: a step that nobody finished in time is started over."""
    from vector_trading.connectors.errors import ChallengeExpired

    try:
        return _auth(env, key, {})
    except ChallengeExpired:
        return _auth(env, key, {})


def _alert_code_needed(
    env: Env,
    key: str,
    environment: str,
    cls: type["Connector"],
    result: Mapping[str, Any],
    run: str,
) -> None:
    """One alert for the scheduled run ``run`` when the step it leaves asks for a code."""
    from vector_trading.connectors.service import utc_now
    from vector_trading.services.alert_check import scheduled_sign_in
    from vector_trading.services.alerts import AlertStore

    if any(item["kind"] == "otp" for item in result["step"]["fields"]):
        alerts = AlertStore(env.settings.db_path, utc_now)
        scheduled_sign_in(alerts, key, environment, cls.name.split()[0], run)


def _step_specs(cls: type["Connector"], step_id: str) -> tuple["FieldSpec", ...]:
    for step in cls.auth_steps:
        if step.id == step_id:
            return step.fields
    return ()


def _step_to_complete(cls: type["Connector"], view: Mapping[str, Any]) -> "AuthStep | None":
    """The step the next ``auth`` call completes, for input collection only.

    The service decides the real transition; an expired or unknown pending step returns
    ``None`` so the service reports it (``CONNECTOR_CHALLENGE_EXPIRED``).
    """
    pending = view.get("pending")
    if pending is None:
        first = cls.auth_steps[0]
        return first if first.fields else None
    expires = pending.get("expires_at")
    if expires and _expiry(expires).endswith("(expired)"):
        return None
    for step in cls.auth_steps:
        if step.id == pending["step_id"]:
            return step
    return None

"""``export keys`` commands: create, list, show and revoke export keys (Spec 38 section 2.5).

The plain key appears only in the result of ``create``; ``list`` and ``show`` never carry a key
or a hash.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import export_act
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError
from vector_trading.services.export_keys import (
    TOPICS,
    ExportKey,
    KeyStore,
    KeyUse,
    export_dir,
    key_state,
)
from vector_trading.services.origins import parse_origin

export_app = typer.Typer(help="Export live changes to other apps.", no_args_is_help=True)
keys_app = typer.Typer(help="Create, list and revoke export keys.", no_args_is_help=True)

KEY_SCHEMA = "vt.export.key.v1"
KEYS_SCHEMA = "vt.export.keys.v1"
REVOKE_SCHEMA = "vt.export.revoke.v1"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
EXPORT_PATH = "/api/v1/export"
SHOWN_ONCE = "Shown once. The app keeps only its hash."

__all__ = ["add"]


def _store(env: Env) -> KeyStore:
    return KeyStore(export_dir(env.settings.home) / "keys.sqlite3")


def _now() -> datetime:
    return datetime.now(UTC)


def _base_url(value: str) -> str:
    base = parse_origin(value)
    if base is None:
        raise ConfigError(
            f"{value!r} is not a base URL: give an exact http(s)://host[:port], with no path"
        )
    return base


def _topic_choices(values: list[str] | None) -> list[str] | None:
    for value in values or []:
        if value not in TOPICS:
            raise typer.BadParameter(f"{value!r} is not one of {', '.join(TOPICS)}")
    return values


def _printable(value: Any) -> Any:
    """A text cell with every control character as ``?``: user agents and origins come from
    clients, and a terminal would run their escape sequences."""
    if not isinstance(value, str):
        return value
    return "".join(ch if ch.isprintable() else "?" for ch in value)


def _text_row(row: dict[str, Any]) -> dict[str, Any]:
    return {name: _printable(value) for name, value in row.items()}


def _row(key: ExportKey, now: datetime) -> dict[str, Any]:
    return {
        "id": key.id,
        "name": key.name,
        "hint": key.hint,
        "topics": list(key.topics),
        "origins": list(key.origins),
        "created_at": key.created_at,
        "expires_at": key.expires_at,
        "state": key_state(key, now),
        "last_used_at": key.last_used_at,
        "last_ip": key.last_ip,
        "last_origin": key.last_origin,
        "last_user_agent": key.last_user_agent,
        "use_count": key.use_count,
    }


def _use(use: KeyUse) -> dict[str, Any]:
    return {
        "ip": use.ip,
        "origin": use.origin,
        "user_agent": use.user_agent,
        "route": use.route,
        "first_seen": use.first_seen,
        "last_seen": use.last_seen,
        "count": use.count,
    }


def _find(store: KeyStore, id_or_name: str) -> ExportKey:
    """The key with this exact id, else the key of this name that is not revoked."""
    keys = store.list()
    for key in keys:
        if key.id == id_or_name:
            return key
    for key in keys:
        if key.name == id_or_name and not key.revoked:
            return key
    raise ConfigError(f"export key '{id_or_name}' not found")


def _create_data(key: ExportKey, plain: str, base: str) -> dict[str, Any]:
    events = f"{base}{EXPORT_PATH}/events"
    mcp = f"{base}{EXPORT_PATH}/mcp"
    bearer = f"Bearer {plain}"
    return {
        "id": key.id,
        "name": key.name,
        "key": plain,
        "hint": key.hint,
        "topics": list(key.topics),
        "origins": list(key.origins),
        "created_at": key.created_at,
        "expires_at": key.expires_at,
        "urls": {
            "events": events,
            "events_with_key": f"{events}?key={plain}",
            "mcp": mcp,
        },
        "curl": f'curl -N -H "Authorization: {bearer}" {events}',
        "mcp_config": {"url": mcp, "headers": {"Authorization": bearer}},
    }


def _create_text(data: dict[str, Any]) -> str:
    urls = data["urls"]
    details = render.record(
        [
            ("ID", data["id"]),
            ("Name", data["name"]),
            ("Topics", data["topics"]),
            ("Origins", data["origins"] or "none"),
            ("Expires", data["expires_at"] or "never"),
        ]
    )
    links = render.record(
        [
            ("Events", urls["events"]),
            ("Events with key", urls["events_with_key"]),
            ("MCP", urls["mcp"]),
            ("curl", data["curl"]),
        ]
    )
    return render.join(f"Key\n    {data['key']}", SHOWN_ONCE, links, details)


_LIST_COLUMNS: list[render.Column] = [
    ("id", "ID", "l"),
    ("name", "Name", "l"),
    ("hint", "Ends", "l"),
    ("topics", "Topics", "l"),
    ("origins", "Origins", "l"),
    ("created_at", "Created", "l"),
    ("expires_at", "Expires", "l"),
    ("state", "State", "l"),
    ("last_used_at", "Last used", "l"),
    ("last_ip", "Last address", "l"),
    ("use_count", "Uses", "r"),
]

_USE_COLUMNS: list[render.Column] = [
    ("ip", "Address", "l"),
    ("origin", "Origin", "l"),
    ("user_agent", "User agent", "l"),
    ("route", "Route", "l"),
    ("first_seen", "First seen", "l"),
    ("last_seen", "Last seen", "l"),
    ("count", "Count", "r"),
]


def _show_text(row: dict[str, Any]) -> str:
    data = _text_row(row)
    record = render.record(
        [
            ("ID", data["id"]),
            ("Name", data["name"]),
            ("Ends with", data["hint"]),
            ("State", data["state"]),
            ("Topics", data["topics"]),
            ("Origins", data["origins"] or "none"),
            ("Created", data["created_at"]),
            ("Expires", data["expires_at"] or "never"),
            ("Last used", data["last_used_at"]),
            ("Last address", data["last_ip"]),
            ("Last origin", data["last_origin"]),
            ("Last user agent", data["last_user_agent"]),
            ("Uses", data["use_count"]),
        ]
    )
    uses = render.table([_text_row(use) for use in row["uses"]], _USE_COLUMNS)
    return render.join(record, render.section("Clients", uses))


def add(app: typer.Typer) -> None:
    app.add_typer(export_app, name="export")
    export_app.add_typer(keys_app, name="keys")
    export_act.add(export_app)

    @cmd(keys_app, "create", KEY_SCHEMA, group="export keys", gateway=True)
    def create_cmd(
        env: Env,
        name: Annotated[
            str, typer.Argument(metavar="NAME", help="A name for the key (1 to 64 characters).")
        ],
        topic: Annotated[
            list[str] | None,
            typer.Option(
                "--topic",
                callback=_topic_choices,
                help=f"A topic the key may read: {', '.join(TOPICS)} (repeat; default: all).",
            ),
        ] = None,
        origin: Annotated[
            list[str] | None,
            typer.Option("--origin", help="A web origin allowed to use the key (repeat)."),
        ] = None,
        expires_days: Annotated[
            int | None,
            typer.Option("--expires-days", min=1, max=3650, help="Expire after N days."),
        ] = None,
        base_url: Annotated[
            str, typer.Option("--base-url", help="The server origin the URLs point at.")
        ] = DEFAULT_BASE_URL,
    ) -> Result:
        """Create an export key; the key is shown once."""
        base = _base_url(base_url)
        now = _now()
        expires_at = None if expires_days is None else now + timedelta(days=expires_days)
        key, plain = _store(env).create(name, topic or None, origin or [], expires_at, now)
        data = _create_data(key, plain, base)
        return Result(KEY_SCHEMA, data, _create_text(data))

    @cmd(keys_app, "list", KEYS_SCHEMA, group="export keys", gateway=True)
    def list_cmd(env: Env) -> Result:
        """List export keys with their usage, newest first."""
        now = _now()
        rows = [_row(key, now) for key in _store(env).list()]
        if rows:
            text = render.table([_text_row(row) for row in rows], _LIST_COLUMNS)
        else:
            text = "No export keys. Create one with: vth export keys create NAME"
        return Result(KEYS_SCHEMA, {"keys": rows}, text)

    @cmd(keys_app, "show", KEY_SCHEMA, group="export keys", gateway=True)
    def show_cmd(
        env: Env,
        id_or_name: Annotated[str, typer.Argument(metavar="ID_OR_NAME", help="Key id or name.")],
    ) -> Result:
        """Show one export key and the clients that used it."""
        store = _store(env)
        key = _find(store, id_or_name)
        data = _row(key, _now())
        data["uses"] = [_use(use) for use in store.uses(key.id)]
        return Result(KEY_SCHEMA, data, _show_text(data))

    @cmd(keys_app, "revoke", REVOKE_SCHEMA, group="export keys", gateway=True)
    def revoke_cmd(
        env: Env,
        id_or_name: Annotated[
            str | None, typer.Argument(metavar="ID_OR_NAME", help="Key id or name.")
        ] = None,
        all_keys: Annotated[bool, typer.Option("--all", help="Revoke every active key.")] = False,
    ) -> Result:
        """Revoke an export key, or every active key with --all."""
        usage = "pass a key id or name, or --all, exactly one"
        if id_or_name is not None and all_keys:
            raise typer.BadParameter(usage)
        store = _store(env)
        now = _now()
        if all_keys:
            ids = [key.id for key in store.list() if key_state(key, now) == "active"]
            count = store.revoke_all(now)
        elif id_or_name is not None:
            target = _find(store, id_or_name)
            count = store.revoke(target.id, now)
            ids = [target.id] if count else []
        else:
            raise typer.BadParameter(usage)
        text = f"revoked {count} key(s); their live streams end within 2 s"
        return Result(REVOKE_SCHEMA, {"revoked": count, "ids": ids}, text)

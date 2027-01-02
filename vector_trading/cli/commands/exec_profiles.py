"""``exec profiles``: the execution profiles on this computer (Spec 44 section 7).

This module reads the arguments, says who may ask and shows the answer. What a file has to hold is
the rule of ``services/execution/profiles/read.py``, what is stored that of ``store.py`` beside it,
and which one an account follows that of ``services/execution/profile_choice.py``. No command here
sends or plans an order.

A bot and a paired device may ``list``, ``show`` and ``check``, and read the choice of an account.
``save``, ``remove`` and a pick with ``use`` run only when a person types them on their own
terminal, and ``check`` reads a path only then (``common.local_file``); from everybody else it
takes the text on standard input.

The command does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands import common
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import CancelledError, ConfigError

profiles_app = typer.Typer(
    help="Execution profiles: the rules of how an order runs.", no_args_is_help=True
)

SCHEMA = "vt.exec.profile.v1"
LIST_SCHEMA = "vt.exec.profiles.list.v1"
CHOICE_SCHEMA = "vt.exec.profiles.choice.v1"

Name = Annotated[
    str, typer.Argument(metavar="ID[@VERSION]", help="An execution profile, such as name@1.0.0.")
]
File = Annotated[str, typer.Argument(help="A YAML file, or - for standard input.")]
Account = Annotated[
    str, typer.Argument(metavar="ACCOUNT", help="The account, such as binance-demo:main.")
]
Pick = Annotated[
    str | None,
    typer.Argument(
        metavar="[ID[@VERSION]|none]",
        help="The execution profile it follows from now on, or none. Without it: what it follows.",
    ),
]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Remove it without the question.")]


def _person(action: str, *forms: str) -> None:
    """Refuse unless a person typed this change on their own terminal."""
    if runner._typed_local(forms):
        return
    raise ConfigError(
        f"vth exec profiles {action} runs only when a person types it on their own terminal; the "
        "gateway, the desktop app, bots, the phone and programs that start vth cannot change "
        "execution profiles or pick one. They may list, show and check them, and read what an "
        "account follows."
    )


def _content(env: Env, file: str) -> bytes:
    """The bytes of ``file``, read no further than one byte above the limit; ``-`` is standard
    input. The caller is checked before the path is touched."""
    from vector_trading.services.execution.profiles.read import MAX_BYTES

    if file == "-":
        return env.stdin_text().encode("utf-8", "surrogateescape")
    common.local_file(
        file, "vth exec profiles check", "FILE", "Pass the file as - on standard input."
    )
    try:
        with Path(file).open("rb") as handle:
            return handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ConfigError(f"cannot read {file}: {exc.strerror or type(exc).__name__}") from exc


def _uses(env: Env, owner: str, name: str, version: str | None) -> list[dict[str, str]]:
    from vector_trading.services.execution.profiles import store

    found = store.uses(env.settings, owner, name, version)
    return [{"kind": use.kind, "name": use.name, "version": use.version} for use in found]


def _source(record: Any) -> str:
    """Where a stored version came from, in a word: ``own``, ``catalog``, ``git`` or ``folder``."""
    from vector_trading.services.execution.profiles.store import LOCAL
    from vector_trading.services.plugin_address import source_of

    if record.owner == LOCAL:
        return "own"
    return str(source_of({"source": dict(record.source)})["kind"])


def _facts(record: Any) -> dict[str, Any]:
    """The record of a stored version as every document here shows it."""
    return {
        "id": record.id, "owner": record.owner, "name": record.name, "version": record.version,
        "source": _source(record), "commit": record.commit, "sha256": record.sha256 or None,
        "stored_at": record.stored_at or None,
    }  # fmt: skip


def _document(status: str, facts: Mapping[str, Any], profile: Any, **more: Any) -> dict[str, Any]:
    """``vt.exec.profile.v1``: what happened, the record, and the file and its rules."""
    from vector_trading.services.execution.profiles import words

    shown = words.document(profile) if profile is not None else {"file": None, "rules": None}
    return {
        "status": status, **facts, "versions": [], "used_by": [], "removed": [], **more, **shown,
    }  # fmt: skip


def _text(data: Mapping[str, Any]) -> str:
    """An execution profile for a person: what it is, then every rule with its kind."""
    file, rules = data["file"], data["rules"]
    head = render.record(
        [
            ("execution profile", data["id"] or data["name"]),
            ("version", data["version"]),
            ("title", file["title"]),
            ("summary", file["summary"]),
            ("status", data["status"]),
            *([("source", data["source"])] if data["source"] else []),
            *([("commit", data["commit"])] if data["commit"] else []),
            *([("stored", data["stored_at"])] if data["stored_at"] else []),
            *([("versions", ", ".join(data["versions"]))] if len(data["versions"]) > 1 else []),
        ]
    )
    columns = [("field", "Field", "l"), ("kind", "Kind", "l"), ("text", "Rule", "l")]
    return render.join(
        head,
        render.table(rules, columns),
        "hard: a run never breaks it. aim: a run follows it when the market allows.",
    )


def _confirm(env: Env, shown: str, found: Sequence[Mapping[str, str]], yes: bool) -> None:
    """Name what uses the execution profile, then ask. One that nothing uses is not asked about."""
    from vector_trading.cli.commands import connectors

    if not found:
        return
    env.notice(f"These use {shown}, and their next order is refused without it:")
    for use in found:
        env.notice(f"  {use['kind']} {use['name']} (version {use['version']})")
    if yes:
        return
    if not connectors._can_prompt(env):
        raise ConfigError(f"pass --yes to remove {shown} without a prompt")
    if not typer.confirm(f"Remove {shown}?", err=True):
        raise CancelledError("cancelled: nothing was removed")


def _add_reads() -> None:
    @cmd(profiles_app, "list", LIST_SCHEMA, group="exec profiles")
    def exec_profiles_list(env: Env) -> Result:
        """List the execution profiles on this computer, each version, and what is wrong with a
        stored file that cannot be used."""
        from vector_trading.services.execution.profiles import store

        items, warnings = [], []
        for record, profile, problem in store.listing(env.settings):
            items.append(
                {
                    **_facts(record),
                    "title": None if profile is None else profile.title,
                    "summary": None if profile is None else profile.summary,
                    "valid": profile is not None,
                    "problem": problem,
                    "used_by": _uses(env, record.owner, record.name, record.version),
                }
            )
            if problem is not None:
                warnings.append(f"{record.id}@{record.version} cannot be used: {problem}")
        shown = [{**item, "state": "ok" if item["valid"] else "cannot be used"} for item in items]
        columns = [
            ("id", "Execution profile", "l"), ("version", "Version", "l"), ("title", "Title", "l"),
            ("source", "Source", "l"), ("state", "State", "l"),
        ]  # fmt: skip
        text = render.table(shown, columns) if shown else "No execution profile is stored here."
        return Result(LIST_SCHEMA, {"items": items}, text, warnings=warnings)

    @cmd(profiles_app, "show", SCHEMA, group="exec profiles")
    def exec_profiles_show(env: Env, name: Name) -> Result:
        """Show every rule of an execution profile: its kind, hard or aim, and one sentence.
        Without a version it is the pinned one, else the highest."""
        from vector_trading.services.execution.profiles import store

        owner, slug, version = store.find(env.settings, name)
        version = version or store.current(env.settings, owner, slug)
        record, profile = store.load(env.settings, owner, slug, str(version))
        data = _document(
            "stored",
            _facts(record),
            profile,
            versions=store.versions(env.settings, owner, slug),
            used_by=_uses(env, owner, slug, record.version),
        )
        return Result(SCHEMA, data, lambda: _text(data))

    @cmd(profiles_app, "check", SCHEMA, group="exec profiles")
    def exec_profiles_check(env: Env, file: File) -> Result:
        """Check the file of an execution profile and show its rules. Nothing is stored."""
        from vector_trading.services.execution.profiles.read import read_profile

        profile = read_profile(_content(env, file))
        facts = {
            "id": None, "owner": None, "name": profile.id, "version": profile.version,
            "source": None, "commit": None, "sha256": None, "stored_at": None,
        }  # fmt: skip
        data = _document("valid", facts, profile)
        return Result(SCHEMA, data, lambda: _text(data))


def _choice_text(data: Mapping[str, Any]) -> str:
    """What an account follows, for a person."""
    if data["id"] is None:
        return f"{data['account']} follows no execution profile."
    problem = data["problem"]
    return render.record(
        [
            ("account", data["account"]),
            ("execution profile", f"{data['id']}@{data['version']}"),
            ("sha256", data["sha256"]),
            ("picked", data["picked_at"]),
            *([("newer here", data["newer"])] if data["newer"] else []),
            *([("problem", f"{problem['code']}: {problem['message']}")] if problem else []),
        ]
    )


def _add_choice() -> None:
    @cmd(profiles_app, "use", CHOICE_SCHEMA, group="exec profiles")
    def exec_profiles_use(env: Env, account: Account, profile: Pick = None) -> Result:
        """Pick the execution profile that the orders of vth exec run on an account follow, or none
        (terminal only); its version and its content are fixed. Without a profile: show it."""
        from vector_trading.cli.commands import connectors
        from vector_trading.cli.commands import exec as command
        from vector_trading.connectors.service import AccountRef
        from vector_trading.services.execution import profile_choice

        key = AccountRef.parse(account).key
        if profile is not None:
            _person("use", profile)
            if profile != profile_choice.NONE:  # a choice can go after its account has gone
                connectors._service(env).get_account(key)
            profile_choice.pick(env.settings, key, profile, command._clock())
        data = profile_choice.document(env.settings, key)
        problem = data["problem"]
        said = f"the next order on {key} is refused: {problem['message']}" if problem else None
        return Result(
            CHOICE_SCHEMA, data, lambda: _choice_text(data), warnings=[said] if said else []
        )


def _add_changes() -> None:
    @cmd(profiles_app, "save", SCHEMA, group="exec profiles", gateway=False)
    def exec_profiles_save(env: Env, file: File) -> Result:
        """Store your own execution profile as local/<id> (terminal only). A stored version never
        changes: a change needs a new version, which stands beside the old one."""
        _person("save", file)
        from vector_trading.services.execution.profiles import store

        record, profile, changed = store.publish(
            env.settings, store.LOCAL, _content(env, file), source={"kind": "file"}
        )
        held = store.versions(env.settings, record.owner, record.name)
        status = "saved" if changed else "unchanged"
        data = _document(status, _facts(record), profile, versions=held)
        return Result(SCHEMA, data, lambda: _text(data))

    @cmd(profiles_app, "remove", SCHEMA, group="exec profiles", gateway=False)
    def exec_profiles_remove(env: Env, name: Name, yes: Yes = False) -> Result:
        """Remove one version, or every version without one (terminal only). It names the accounts
        and strategies that use it, and asks: their next order is then refused."""
        _person("remove", name)
        from vector_trading.services import plugin_exec_profiles
        from vector_trading.services.execution.profiles import store

        owner, slug, version = store.find(env.settings, name)
        held = store.versions(env.settings, owner, slug)
        shown = f"{owner}/{slug}" + (f"@{version}" if version else "")
        if version is not None and version not in held:
            raise ConfigError(
                f"{shown} is not on this computer; its versions here: {', '.join(held)}"
            )
        used = _uses(env, owner, slug, version)
        _confirm(env, shown, used, yes)
        gone = plugin_exec_profiles.remove_stored(env.settings, owner, slug, version)
        facts = {
            "id": f"{owner}/{slug}", "owner": owner, "name": slug, "version": version,
            "source": None, "commit": None, "sha256": None, "stored_at": None,
        }  # fmt: skip
        left = store.versions(env.settings, owner, slug)
        data = _document("removed", facts, None, versions=left, used_by=used, removed=gone)
        text = f"Removed {owner}/{slug} {', '.join(gone)}."
        if left:
            text += f" Still here: {', '.join(left)}."
        return Result(SCHEMA, data, text)


def add(app: typer.Typer) -> None:
    """Put ``profiles`` below ``app``, the group ``exec``."""
    _add_reads()
    _add_choice()
    _add_changes()
    app.add_typer(profiles_app, name="profiles")

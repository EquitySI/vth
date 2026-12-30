"""``bots`` commands: the bots of a home, their content and their audit log (Spec 31 section 7.3).

Every command builds the store of the home, creates the chief of staff when it is missing and
then works on the bot directories. Writes read their content from standard input (the positional
``-``), so the shell never carries the text of an instruction, a note or a file in the argv.
Every mutating command re-checks its target bot or department inside the bots lock (Spec 32
section 5.8).

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects, so an optional positional stays a positional.
"""

import os
import sys
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import EXIT_USER, Env, Result, cmd

if TYPE_CHECKING:
    from vector_trading.services.bots.content import BotContent
    from vector_trading.services.bots.departments import Departments
    from vector_trading.services.bots.schedule_store import ScheduleStore
    from vector_trading.services.bots.shared import SharedSkills
    from vector_trading.services.bots.store import BotStore

bots_app = typer.Typer(
    help="Bots: named agents that work in their own directory.", no_args_is_help=True
)
agent_app = typer.Typer(help="The instructions of a bot (AGENTS.md).", no_args_is_help=True)
soul_app = typer.Typer(help="The soul of a bot (SOUL.md).", no_args_is_help=True)
profile_app = typer.Typer(help="The profile files and skills of a bot.", no_args_is_help=True)
templates_app = typer.Typer(help="The templates a bot can start from.", no_args_is_help=True)
skills_app = typer.Typer(help="The skills of a bot.", no_args_is_help=True)
shared_skills_app = typer.Typer(help="The skills shared by every bot.", no_args_is_help=True)
memory_app = typer.Typer(help="The memory of a bot.", no_args_is_help=True)
files_app = typer.Typer(help="The files of a bot.", no_args_is_help=True)

__all__ = ["add"]

MAX_AUDIT_LINES = 1000


def _clock() -> datetime:
    """The current time of the commands (UTC, aware)."""
    return datetime.now(UTC)


def _actor() -> str:
    """Who runs the command: the user, the Father or a bot (Spec 31 section 12.3)."""
    bot_id = os.environ.get("VT_BOT_ID", "").strip()
    if not bot_id:
        return "user"
    return "father" if bot_id == "father" else f"bot:{bot_id}"


def _origin(env: Env) -> str:
    """Where the command comes from: ``local`` or ``remote`` (Spec 31 section 12.3)."""
    shared = env.shared
    if shared is not None:
        extra = getattr(shared, "extra", None) or {}
        origin = extra.get("origin")
        if origin:
            return str(origin)
    return "local"


class _TakenBotIds:
    """The ids a made bot id may not be: the reserved ones and every name in the bots folder."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def __contains__(self, bot_id: object) -> bool:
        from vector_trading.services.bots.ids import RESERVED, RESERVED_NEW

        if bot_id in RESERVED or bot_id in RESERVED_NEW:
            return True
        return os.path.lexists(self._root / str(bot_id))


@dataclass
class _Services:
    """The store and the departments of one home."""

    store: "BotStore"
    departments: "Departments"


def _services(env: Env) -> _Services:
    """The services of the home of this call, with the Father in place."""
    from vector_trading.services.bots.departments import Departments
    from vector_trading.services.bots.paths import bots_root
    from vector_trading.services.bots.store import BotStore

    home = env.settings.home
    departments = Departments(bots_root(home), _clock)
    store = BotStore(
        home,
        _clock,
        departments=departments,
        actor=_actor(),
        origin=_origin(env),
    )
    store.ensure_father()
    return _Services(store=store, departments=departments)


def _content(env: Env) -> "BotContent":
    """The content service of the home of this call."""
    from vector_trading.services.bots.content import BotContent

    return BotContent(_services(env).store)


def _shared(env: Env) -> "SharedSkills":
    """The shared skills of the home of this call."""
    from vector_trading.services.bots.shared import SharedSkills

    return SharedSkills(_services(env).store)


def _stdin(env: Env, marker: str) -> str:
    """The content of a write: standard input when the positional is ``-``."""
    from vector_trading.services.bots.errors import BotInvalid

    if marker != "-":
        raise BotInvalid("the content is read from standard input", reason="stdin")
    try:
        return env.stdin_text()
    except UnicodeDecodeError as exc:
        raise BotInvalid("standard input is not valid UTF-8 text", reason="content") from exc


def _stdin_bytes(env: Env, limit: int) -> bytes:
    """At most ``limit + 1`` bytes of standard input (the gateway's ``stdin`` as UTF-8 text)."""
    if env.call.stdin is not None:
        return env.call.stdin.encode("utf-8")[: limit + 1]
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:
        return sys.stdin.read(limit + 1).encode("utf-8")
    data = buffer.read(limit + 1)
    return data if isinstance(data, bytes) else bytes(data)


def _avatar_text(data: dict[str, Any]) -> str:
    """The text form of ``vt.bots.avatar.v1``."""
    picture = data["picture"] or {}
    return render.record(
        [
            ("bot", data["bot_id"]),
            ("style", data["style"]),
            ("tint", data["tint"]),
            ("custom", data["custom"]),
            ("picture", picture.get("mime")),
            ("bytes", picture.get("bytes")),
        ]
    )


def _status(env: Env, infos: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """``replying``, ``paused`` and ``last_spoke_at`` of each bot of ``infos``, by bot id."""
    from vector_trading.services.bots.needs import agent_status
    from vector_trading.services.chat.harnesses import get_chat_dir

    return agent_status(
        _schedules(env),
        infos,
        chat_db=get_chat_dir(env.settings.home) / "chat.sqlite3",
        jobs_db=env.settings.data_dir / "jobs.sqlite3",
        clock=_clock,
    )


def _status_word(info: dict[str, Any]) -> str:
    """One word for the list: off, replying, paused or idle."""
    if not info["enabled"]:
        return "off"
    if info["replying"]:
        return "replying"
    return "paused" if info["paused"] else "idle"


def _schedules(env: Env) -> "ScheduleStore":
    """The schedule store of the home of this call."""
    from vector_trading.services.bots.schedule_store import ScheduleStore

    services = _services(env)
    return ScheduleStore(
        env.settings.home,
        _clock,
        departments=services.departments,
        actor=_actor(),
        origin=_origin(env),
    )


def _bot_record(info: dict[str, Any]) -> str:
    """The text form of one bot."""
    harness = info.get("harness") or {}
    stats = info.get("stats") or {}
    return render.record(
        [
            ("id", info.get("id")),
            ("name", info.get("name")),
            ("description", info.get("description")),
            ("kind", info.get("kind")),
            ("enabled", info.get("enabled")),
            ("template", info.get("template")),
            ("department", info.get("department")),
            ("is_head", info.get("is_head")),
            ("harness", harness.get("name")),
            ("model", harness.get("model")),
            ("reasoning", harness.get("reasoning")),
            ("extra_args", harness.get("extra_args")),
            ("platform_access", info.get("platform_access")),
            ("dir", info.get("dir")),
            ("created_at", info.get("created_at")),
            ("updated_at", info.get("updated_at")),
            ("skills", stats.get("skills")),
            ("memory_files", stats.get("memory_files")),
            ("memory_bytes", stats.get("memory_bytes")),
            ("files", stats.get("files")),
            ("files_bytes", stats.get("files_bytes")),
            ("over_limit", stats.get("over_limit")),
        ]
    )


def _profile_text(data: dict[str, Any]) -> str:
    """The text form of ``vt.bots.profile.v1``."""
    files = data["files"]
    head = render.record(
        [
            ("bot", data["bot"]),
            ("template", data["template"]),
            *(
                (name, f"{entry['bytes']} bytes{' (default)' if entry['default'] else ''}")
                for name, entry in files.items()
            ),
        ]
    )
    table = render.table(
        data["skills"],
        [
            ("name", "Skill", "l"),
            ("source", "Source", "l"),
            ("path", "Path", "l"),
            ("description", "Description", "l"),
        ],
    )
    return render.join(head, table)


def _templates_text(data: dict[str, Any]) -> str:
    """The text form of ``vt.bots.templates.v1``: one line per template."""
    rows = [{**item, "skills": ", ".join(item["skills"])} for item in data["items"]]
    return render.table(
        rows,
        [
            ("id", "ID", "l"),
            ("name", "Name", "l"),
            ("version", "Version", "r"),
            ("department", "Department", "l"),
            ("available", "Available", "l"),
            ("skills", "Skills", "l"),
            ("description", "Description", "l"),
        ],
    )


def _template_text(data: dict[str, Any]) -> str:
    """The text form of ``bots templates show``: the manifest, then the three profile files."""
    head = render.record(
        [
            ("id", data["id"]),
            ("name", data["name"]),
            ("version", data["version"]),
            ("description", data["description"]),
            ("skills", ", ".join(data["skills"])),
            ("role", data["role"]),
            ("department", data["department"]),
            ("harness", data["harness"]),
            ("model", data["model"]),
            ("head", data["head"]),
            ("reach", ", ".join(data["reach"])),
            ("available", data["available"]),
            ("reason", data["reason"]),
        ]
    )
    files = (("AGENTS.md", "agents_md"), ("SOUL.md", "soul_md"), ("MEMORY.md", "memory_md"))
    return render.join(head, *(f"--- {label} ---\n{data[key]}" for label, key in files))


def _migrate_text(data: dict[str, Any]) -> str:
    """The text form of ``vt.bots.migrate.v1``: one line per step."""
    rows = [{"bot": bot["id"], **step} for bot in data["bots"] for step in bot["steps"]]
    head = render.record(
        [
            ("from", data["from"]),
            ("to", data["to"]),
            ("dry_run", data["dry_run"]),
            ("conflicts", data["conflicts"]),
        ]
    )
    table = render.table(
        rows,
        [
            ("bot", "Bot", "l"),
            ("step", "Step", "l"),
            ("status", "Status", "l"),
            ("detail", "Detail", "l"),
        ],
    )
    return render.join(head, table)


def add(app: typer.Typer) -> None:
    """Register the ``bots`` commands."""
    app.add_typer(bots_app, name="bots")
    bots_app.add_typer(agent_app, name="agent")
    bots_app.add_typer(soul_app, name="soul")
    bots_app.add_typer(profile_app, name="profile")
    bots_app.add_typer(templates_app, name="templates")
    bots_app.add_typer(skills_app, name="skills")
    bots_app.add_typer(shared_skills_app, name="shared-skills")
    bots_app.add_typer(memory_app, name="memory")
    bots_app.add_typer(files_app, name="files")

    # -- list ---------------------------------------------------------------------------------

    @cmd(bots_app, "list", "vt.bots.list.v1", group="bots")
    def bots_list(
        env: Env,
        department: Annotated[
            str | None, typer.Option("--department", help="Only the bots of this department.")
        ] = None,
        unassigned: Annotated[
            bool, typer.Option("--unassigned", help="Only the bots in no department.")
        ] = False,
    ) -> Result:
        """List the bots: the Father, then the departments, then the unassigned ones."""
        from vector_trading.services.bots.errors import BotInvalid, DepartmentNotFound

        if department is not None and unassigned:
            raise BotInvalid("use either --department or --unassigned, not both", reason="options")
        services = _services(env)
        infos = {info["id"]: info for info in services.store.list()}
        content = services.departments.load()
        rest = content.unassigned
        if department is not None:
            target = next((d for d in content.departments if d.id == department), None)
            if target is None:
                raise DepartmentNotFound(f"department '{department}' not found")
            ids = [member for member in target.members if member in infos]
        elif unassigned:
            ids = rest
        else:
            ids = ["father"] if "father" in infos else []
            for dept in content.departments:
                ids.extend(member for member in dept.members if member in infos)
            ids.extend(rest)
        items = [infos[bot_id] for bot_id in ids]
        status = _status(env, items)
        for info in items:
            info.update(status[info["id"]], avatar=services.store.avatar(info["id"]))
        rows = [
            {
                "id": info["id"],
                "name": info["name"],
                "department": info["department"],
                "harness": info["harness"]["name"],
                "model": info["harness"]["model"],
                "enabled": info["enabled"],
                "status": _status_word(info),
                "last_spoke_at": info["last_spoke_at"],
            }
            for info in items
        ]
        table = render.table(
            rows,
            [
                ("id", "ID", "l"),
                ("name", "Name", "l"),
                ("department", "Department", "l"),
                ("harness", "Harness", "l"),
                ("model", "Model", "l"),
                ("enabled", "Enabled", "l"),
                ("status", "Status", "l"),
                ("last_spoke_at", "Last spoke", "l"),
            ],
        )
        return Result(
            "vt.bots.list.v1",
            {"items": items, "total": len(items)},
            table,
            warnings=content.warnings,
        )

    # -- show ---------------------------------------------------------------------------------

    @cmd(bots_app, "show", "vt.bots.show.v1", group="bots")
    def bots_show(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Show one bot and its statistics."""
        store = _services(env).store
        info = {**store.info(store.get(bot_id)), "avatar": store.avatar(bot_id)}
        return Result("vt.bots.show.v1", info, _bot_record(info))

    # -- avatar -------------------------------------------------------------------------------

    @cmd(bots_app, "avatar", "vt.bots.avatar.v1", group="bots")
    def bots_avatar(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        style: Annotated[
            int | None, typer.Option("--style", help="Generated mark, 0 to 7 (drops a picture).")
        ] = None,
        tint: Annotated[
            int | None,
            typer.Option("--tint", help="Colour behind the mark, 0 to 5 (drops a picture)."),
        ] = None,
        custom: Annotated[
            str | None,
            typer.Option(
                "--custom", help="Your own colour behind the mark, as '#2f6f9f' (drops a picture)."
            ),
        ] = None,
        picture: Annotated[
            str | None,
            typer.Option(
                "--file",
                help="'-' reads a PNG, JPEG or WebP picture, or its base64, from standard input.",
            ),
        ] = None,
        read: Annotated[bool, typer.Option("--read", help="Add the picture as base64.")] = False,
    ) -> Result:
        """Show or change the picture of a bot: a generated mark or a picture of at most 256 KiB."""
        from vector_trading.services.bots import avatar
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import BotInvalid

        store = _services(env).store
        store.get(bot_id)
        marked = style is not None or tint is not None or custom is not None
        if picture is not None and marked:
            raise BotInvalid("use either --file or a mark (--style, a colour)", reason="options")
        if tint is not None and custom is not None:
            raise BotInvalid("use either --tint or --custom, not both", reason="options")
        if picture is not None and picture != "-":
            raise BotInvalid(
                "--file takes '-': the picture comes on standard input", reason="stdin"
            )
        if picture is not None or marked:
            with authorized(env.settings.home, "bots avatar", bot_id, "self-or-member"):
                if picture is not None:
                    raw = _stdin_bytes(env, 2 * avatar.MAX_PICTURE_BYTES)
                    avatar.set_picture(store.root, bot_id, raw)
                else:
                    avatar.set_mark(store.root, bot_id, style=style, tint=tint, custom=custom)
            store.audit.write(
                kind="mutation",
                actor=store.actor,
                origin=store.origin,
                command="bots avatar",
                target=bot_id,
                ok=True,
            )
        data = avatar.read_avatar(store.root, bot_id, data=read)
        return Result("vt.bots.avatar.v1", data, lambda: _avatar_text(data))

    # -- needs --------------------------------------------------------------------------------

    @cmd(bots_app, "needs", "vt.bots.needs.v1", group="bots")
    def bots_needs(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        seen: Annotated[
            bool,
            typer.Option(
                "--seen", help="Close the failed runs, confirmations and questions listed now."
            ),
        ] = False,
    ) -> Result:
        """What a bot needs from you: failed runs, confirmations, questions and share requests."""
        from vector_trading.services.bots.needs import needs
        from vector_trading.services.chat.harnesses import get_db_path

        data = needs(_schedules(env), bot_id, chat_db=get_db_path(env.settings.home), seen=seen)
        table = render.table(
            data["items"],
            [
                ("kind", "Kind", "l"),
                ("title", "Title", "l"),
                ("detail", "Detail", "l"),
                ("at", "At", "l"),
            ],
        )
        head = render.record([("open", data["total"]), ("closed", data["closed"])])
        return Result("vt.bots.needs.v1", data, render.join(head, table))

    # -- create -------------------------------------------------------------------------------

    @cmd(bots_app, "create", "vt.bots.create.v1", group="bots")
    def bots_create(
        env: Env,
        bot_id: Annotated[
            str | None,
            typer.Argument(help="Id of the new bot; made from its name when left out."),
        ] = None,
        name: Annotated[
            str | None, typer.Option("--name", help="Display name (default: from the id).")
        ] = None,
        description: Annotated[
            str | None, typer.Option("--description", help="What the bot does.")
        ] = None,
        department: Annotated[
            str | None, typer.Option("--department", help="Department the bot joins.")
        ] = None,
        harness: Annotated[
            str | None, typer.Option("--harness", help="Harness the bot chats with.")
        ] = None,
        model: Annotated[str | None, typer.Option("--model", help="Model of the harness.")] = None,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", help="Reasoning effort of the harness.")
        ] = None,
        platform_access: Annotated[
            str | None,
            typer.Option("--platform-access", help="Read-only platform access: read or none."),
        ] = None,
        extra_args: Annotated[
            list[str] | None, typer.Option("--arg", help="Extra harness argument (repeat).")
        ] = None,
        template: Annotated[
            str | None,
            typer.Option("--template", help="Start from this template (vth bots templates list)."),
        ] = None,
    ) -> Result:
        """Create a bot with its directory, its instructions and its memory index."""
        from vector_trading.cli.commands.common import local_program_setting
        from vector_trading.services.bots._lock import bots_lock
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import BotInvalid
        from vector_trading.services.bots.ids import id_from_name
        from vector_trading.services.bots.template_store import hireable

        if extra_args is not None:
            local_program_setting(
                "bots create", "--arg", None, extra_args,
                f"Create the bot without --arg, then run on your terminal: "
                f"vth bots edit {bot_id or '<bot_id>'} --arg FLAG",
            )  # fmt: skip

        started_from = None if template is None else hireable(template)
        services = _services(env)
        guard = (
            authorized(env.settings.home, "bots create", department, "department")
            if department is not None
            else nullcontext()
        )
        # The id is chosen under the lock that the create then holds, so two creates never
        # take one id (Spec 31 section 2.2).
        with bots_lock(services.store.root), guard:
            if bot_id is None:
                made_from = name
                if made_from is None and started_from is not None:
                    made_from = started_from.name
                if made_from is None:
                    raise BotInvalid("give the bot a name or an id", reason="name")
                bot_id = id_from_name(made_from, _TakenBotIds(services.store.root))
            info = services.store.create(
                bot_id,
                name=name,
                description=description,
                department=department,
                harness=harness,
                model=model,
                reasoning=reasoning,
                platform_access=platform_access,
                extra_args=extra_args,
                template=started_from,
            )
            if started_from is not None:
                from vector_trading.services.bots.avatar import set_mark

                set_mark(
                    services.store.root,
                    bot_id,
                    style=started_from.avatar_style,
                    tint=started_from.avatar_tint,
                )
        info = services.store.info(services.store.get(bot_id))
        return Result("vt.bots.create.v1", info, _bot_record(info))

    # -- templates ----------------------------------------------------------------------------

    @cmd(templates_app, "list", "vt.bots.templates.v1", group="bots templates")
    def bots_templates_list(env: Env) -> Result:
        """List the templates that ship with vth."""
        from vector_trading.services.bots.template_store import list_templates

        items = [template.summary() for template in list_templates()]
        data = {"items": items, "total": len(items)}
        return Result("vt.bots.templates.v1", data, lambda: _templates_text(data))

    @cmd(templates_app, "show", "vt.bots.templates.show.v1", group="bots templates")
    def bots_templates_show(
        env: Env, template_id: Annotated[str, typer.Argument(help="Template id.")]
    ) -> Result:
        """Show one template: its manifest and its AGENTS.md, SOUL.md and MEMORY.md."""
        from vector_trading.services.bots.template_store import load_template

        data = load_template(template_id).detail()
        return Result("vt.bots.templates.show.v1", data, lambda: _template_text(data))

    # -- edit ---------------------------------------------------------------------------------

    @cmd(bots_app, "edit", "vt.bots.edit.v1", group="bots")
    def bots_edit(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        name: Annotated[str | None, typer.Option("--name", help="New display name.")] = None,
        description: Annotated[
            str | None, typer.Option("--description", help="New description.")
        ] = None,
        harness: Annotated[
            str | None, typer.Option("--harness", help="New harness of the bot.")
        ] = None,
        model: Annotated[str | None, typer.Option("--model", help="New model.")] = None,
        clear_model: Annotated[
            bool, typer.Option("--clear-model", help="Remove the model.")
        ] = False,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", help="New reasoning effort.")
        ] = None,
        clear_reasoning: Annotated[
            bool, typer.Option("--clear-reasoning", help="Remove the reasoning effort.")
        ] = False,
        platform_access: Annotated[
            str | None, typer.Option("--platform-access", help="Read-only platform access.")
        ] = None,
        extra_args: Annotated[
            list[str] | None, typer.Option("--arg", help="Extra harness argument (repeat).")
        ] = None,
        clear_args: Annotated[
            bool, typer.Option("--clear-args", help="Remove every extra harness argument.")
        ] = False,
    ) -> Result:
        """Change the configuration of a bot.

        ``--arg`` works only on a person's own terminal (:func:`common.local_program_setting`);
        ``--clear-args`` works for every caller the scopes allow.
        """
        from vector_trading.cli.commands.common import local_program_setting
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.store import UNSET

        if extra_args is not None:
            local_program_setting(
                "bots edit", "--arg", None, extra_args,
                f"Run it on your terminal: vth bots edit {bot_id} --arg FLAG",
            )  # fmt: skip

        store = _services(env).store
        with authorized(env.settings.home, "bots edit", bot_id, "member"):
            info = store.edit(
                bot_id,
                name=name,
                description=description,
                harness=UNSET if harness is None else harness,
                model=UNSET if model is None else model,
                reasoning=UNSET if reasoning is None else reasoning,
                platform_access=UNSET if platform_access is None else platform_access,
                extra_args=UNSET if extra_args is None else extra_args,
                clear_model=clear_model,
                clear_reasoning=clear_reasoning,
                clear_args=clear_args,
            )
        return Result("vt.bots.edit.v1", info, _bot_record(info))

    # -- enable and disable -------------------------------------------------------------------

    @cmd(bots_app, "enable", "vt.bots.state.v1", group="bots")
    def bots_enable(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Enable a bot."""
        from vector_trading.services.bots.authority import authorized

        store = _services(env).store
        with authorized(env.settings.home, "bots enable", bot_id, "member"):
            info = store.set_enabled(bot_id, True)
        return Result("vt.bots.state.v1", info, f"Bot {info['id']} is enabled")

    @cmd(bots_app, "disable", "vt.bots.state.v1", group="bots")
    def bots_disable(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Disable a bot."""
        from vector_trading.services.bots.authority import authorized

        store = _services(env).store
        with authorized(env.settings.home, "bots disable", bot_id, "member"):
            info = store.set_enabled(bot_id, False)
        return Result("vt.bots.state.v1", info, f"Bot {info['id']} is disabled")

    # -- delete -------------------------------------------------------------------------------

    @cmd(bots_app, "delete", "vt.bots.delete.v1", group="bots")
    def bots_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        purge: Annotated[
            bool, typer.Option("--purge", help="Delete the directory for good, not to the trash.")
        ] = False,
    ) -> Result:
        """Delete a bot; the directory goes to the trash unless ``--purge`` is given."""
        from vector_trading.services.bots.authority import authorized

        services = _services(env)
        # The store takes the bot out of its department and moves its directory in one lock.
        with authorized(env.settings.home, "bots delete", bot_id, "member"):
            outcome = services.store.delete(bot_id, purge=purge)
        text = (
            f"Deleted bot {outcome['id']} (kept in {outcome['trash']})"
            if outcome["trash"]
            else f"Deleted bot {outcome['id']} (purged)"
        )
        return Result("vt.bots.delete.v1", outcome, text)

    # -- move ---------------------------------------------------------------------------------

    @cmd(bots_app, "move", "vt.bots.move.v1", group="bots")
    def bots_move(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        department: Annotated[
            str | None, typer.Option("--department", help="Department the bot joins.")
        ] = None,
        position: Annotated[
            int | None, typer.Option("--position", help="Index in the department (0-based).")
        ] = None,
        unassigned: Annotated[
            bool, typer.Option("--unassigned", help="Leave every department.")
        ] = False,
    ) -> Result:
        """Move a bot into a department or out of every one."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import BotForbidden, BotInvalid

        if department is not None and unassigned:
            raise BotInvalid("use either --department or --unassigned, not both", reason="options")
        if department is None and not unassigned:
            raise BotInvalid("use either --department or --unassigned", reason="options")
        if position is not None and department is None:
            raise BotInvalid("--position needs --department", reason="options")
        services = _services(env)
        store = services.store
        with authorized(env.settings.home, "bots move", bot_id, "member"):
            bot = store.get(bot_id)
            if bot.kind == "father":
                raise BotForbidden("the chief of staff cannot be moved", reason="father")
            if department is not None:
                with authorized(env.settings.home, "bots move", department, "department"):
                    outcome = services.departments.move_bot(bot_id, department, position)
            else:
                outcome = services.departments.move_bot(bot_id, None, position)
            store.audit.write(
                kind="mutation",
                actor=store.actor,
                origin=store.origin,
                command="bots move",
                target=bot_id,
                ok=True,
                code=None,
                exit=None,
                duration_ms=0,
            )
        info = store.info(store.get(bot_id))
        data = {
            "bot": info,
            "from": outcome.from_department,
            "to": outcome.to_department,
            "position": outcome.position,
        }
        source = outcome.from_department
        target = outcome.to_department
        if source and target:
            text = f"Moved {bot_id} from {source} to {target}"
        elif target:
            text = f"Moved {bot_id} to {target}"
        elif source:
            text = f"Moved {bot_id} from {source} to no department"
        else:
            text = f"Moved {bot_id} to no department"
        return Result("vt.bots.move.v1", data, text)

    # -- agent --------------------------------------------------------------------------------

    @cmd(agent_app, "show", "vt.bots.agent.show.v1", group="bots agent")
    def bots_agent_show(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Show the instructions of a bot (the user part of AGENTS.md)."""
        data = _content(env).agent_show(bot_id)
        return Result("vt.bots.agent.show.v1", data, data["text"])

    @cmd(agent_app, "set", "vt.bots.agent.set.v1", group="bots agent")
    def bots_agent_set(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write the instructions of a bot from standard input."""
        from vector_trading.services.bots.authority import authorized

        text = _stdin(env, source)
        content = _content(env)
        with authorized(env.settings.home, "bots agent set", bot_id, "member"):
            data = content.agent_set(bot_id, text, if_match=if_match)
        return Result(
            "vt.bots.agent.set.v1", data, f"Saved AGENT.md of {bot_id} ({data['bytes']} bytes)"
        )

    @cmd(agent_app, "reset", "vt.bots.agent.set.v1", group="bots agent")
    def bots_agent_reset(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """Write the default instructions of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots agent reset", bot_id, "member"):
            data = content.agent_reset(bot_id)
        return Result(
            "vt.bots.agent.set.v1", data, f"Saved AGENT.md of {bot_id} ({data['bytes']} bytes)"
        )

    # -- soul ---------------------------------------------------------------------------------

    @cmd(soul_app, "show", "vt.bots.soul.v1", group="bots soul")
    def bots_soul_show(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Show the soul of a bot (SOUL.md)."""
        data = _content(env).soul_show(bot_id)
        return Result("vt.bots.soul.v1", data, data["text"])

    @cmd(soul_app, "set", "vt.bots.soul.v1", group="bots soul")
    def bots_soul_set(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write the soul of a bot from standard input."""
        from vector_trading.services.bots.authority import authorized

        text = _stdin(env, source)
        content = _content(env)
        with authorized(env.settings.home, "bots soul set", bot_id, "member"):
            data = content.soul_set(bot_id, text, if_match=if_match)
        return Result("vt.bots.soul.v1", data, f"Saved SOUL.md of {bot_id} ({data['bytes']} bytes)")

    @cmd(soul_app, "reset", "vt.bots.soul.v1", group="bots soul")
    def bots_soul_reset(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Write the default soul of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots soul reset", bot_id, "member"):
            data = content.soul_reset(bot_id)
        return Result("vt.bots.soul.v1", data, f"Saved SOUL.md of {bot_id} ({data['bytes']} bytes)")

    # -- profile ------------------------------------------------------------------------------

    @cmd(profile_app, "show", "vt.bots.profile.v1", group="bots profile")
    def bots_profile_show(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """Show the profile of a bot: AGENTS.md, SOUL.md, MEMORY.md and the skills."""
        data = _content(env).profile_show(bot_id)
        return Result("vt.bots.profile.v1", data, lambda: _profile_text(data))

    # -- migrate ------------------------------------------------------------------------------

    @cmd(bots_app, "migrate", "vt.bots.migrate.v1", group="bots", gateway=False)
    def bots_migrate(
        env: Env,
        dry_run: Annotated[
            bool, typer.Option("--dry-run", help="List what would be done and write nothing.")
        ] = False,
        rollback: Annotated[
            bool,
            typer.Option("--rollback", help="Go back to layout 1, for an older version of vth."),
        ] = False,
    ) -> Result:
        """Move the bots to layout 2 now, or back to layout 1 with --rollback."""
        from vector_trading.services.bots import layout, layout_rollback
        from vector_trading.services.bots.paths import bots_root

        root = bots_root(env.settings.home)
        common: dict[str, Any] = {
            "dry_run": dry_run,
            "clock": _clock,
            "actor": _actor(),
            "origin": _origin(env),
        }
        if rollback:
            report = layout_rollback.rollback_home(root, **common)
        else:
            report = layout.migrate_home(root, force=True, **common)
        data = report.as_dict()
        warnings = [f"bot '{bot_id}' failed: {message}" for bot_id, message in report.failed]
        return Result(
            "vt.bots.migrate.v1",
            data,
            lambda: _migrate_text(data),
            exit_code=EXIT_USER if report.failed else 0,
            warnings=warnings,
        )

    # -- skills -------------------------------------------------------------------------------

    @cmd(skills_app, "list", "vt.bots.skills.list.v1", group="bots skills")
    def bots_skills_list(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """List the skills of a bot, each with its switch."""
        from vector_trading.services.bots import skill_switch

        content = _content(env)
        data = content.skills_list(bot_id)
        skill_switch.decorate(data["items"], skill_switch.disabled(content.root, bot_id), _clock())
        rows = [
            {
                "name": item["name"],
                "description": item["description"],
                "bytes": item["bytes"],
                "valid": item["valid"],
                "enabled": item["enabled"],
                "new": item["new"],
            }
            for item in data["items"]
        ]
        table = render.table(
            rows,
            [
                ("name", "Name", "l"),
                ("description", "Description", "l"),
                ("bytes", "Bytes", "r"),
                ("valid", "Valid", "l"),
                ("enabled", "On", "l"),
                ("new", "New", "l"),
            ],
        )
        return Result("vt.bots.skills.list.v1", data, table)

    @cmd(skills_app, "show", "vt.bots.skills.show.v1", group="bots skills")
    def bots_skills_show(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
    ) -> Result:
        """Show one skill of a bot."""
        data = _content(env).skills_show(bot_id, skill)
        return Result("vt.bots.skills.show.v1", data, data["text"])

    @cmd(skills_app, "set", "vt.bots.skills.set.v1", group="bots skills")
    def bots_skills_set(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write one skill of a bot from standard input."""
        from vector_trading.services.bots.authority import authorized

        text = _stdin(env, source)
        content = _content(env)
        with authorized(env.settings.home, "bots skills set", bot_id, "self-or-member"):
            data = content.skills_set(bot_id, skill, text, if_match=if_match)
        return Result("vt.bots.skills.set.v1", data, f"Saved skill {skill} of {bot_id}")

    @cmd(skills_app, "delete", "vt.bots.skills.delete.v1", group="bots skills")
    def bots_skills_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
    ) -> Result:
        """Delete one skill of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots skills delete", bot_id, "self-or-member"):
            data = content.skills_delete(bot_id, skill)
        return Result("vt.bots.skills.delete.v1", data, f"Deleted skill {skill} of {bot_id}")

    def _switch(env: Env, bot_id: str, skill: str, on: bool) -> Result:
        from vector_trading.services.bots import skill_switch
        from vector_trading.services.bots.authority import authorized

        command = "bots skills enable" if on else "bots skills disable"
        content = _content(env)
        names = [item["name"] for item in content.skills_list(bot_id)["items"]]
        with authorized(env.settings.home, command, bot_id, "self-or-member"):
            changed = skill_switch.set_switch(content.root, bot_id, skill, on, names)
        if changed:
            content._audit(command, bot_id)
        data = {"bot_id": bot_id, "name": skill, "enabled": on, "changed": changed}
        word = "on" if on else "off"
        return Result("vt.bots.skills.switch.v1", data, f"Skill {skill} of {bot_id} is {word}")

    @cmd(skills_app, "enable", "vt.bots.skills.switch.v1", group="bots skills")
    def bots_skills_enable(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
    ) -> Result:
        """Switch one skill of a bot on: it is copied into the bot's turns again."""
        return _switch(env, bot_id, skill, True)

    @cmd(skills_app, "disable", "vt.bots.skills.switch.v1", group="bots skills")
    def bots_skills_disable(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
    ) -> Result:
        """Switch one skill of a bot off: it is not copied into the bot's turns."""
        return _switch(env, bot_id, skill, False)

    # -- shared skills ------------------------------------------------------------------------

    @cmd(shared_skills_app, "list", "vt.bots.shared_skills.list.v1", group="bots shared-skills")
    def bots_shared_skills_list(env: Env) -> Result:
        """List the skills shared by every bot."""
        data = _shared(env).list()
        rows = [
            {
                "name": item["name"],
                "description": item["description"],
                "bytes": item["bytes"],
                "valid": item["valid"],
            }
            for item in data["items"]
        ]
        table = render.table(
            rows,
            [
                ("name", "Name", "l"),
                ("description", "Description", "l"),
                ("bytes", "Bytes", "r"),
                ("valid", "Valid", "l"),
            ],
        )
        return Result("vt.bots.shared_skills.list.v1", data, table)

    @cmd(shared_skills_app, "show", "vt.bots.shared_skills.show.v1", group="bots shared-skills")
    def bots_shared_skills_show(
        env: Env, skill: Annotated[str, typer.Argument(help="Skill name.")]
    ) -> Result:
        """Show one shared skill."""
        data = _shared(env).show(skill)
        return Result("vt.bots.shared_skills.show.v1", data, data["text"])

    @cmd(shared_skills_app, "set", "vt.bots.shared_skills.set.v1", group="bots shared-skills")
    def bots_shared_skills_set(
        env: Env,
        skill: Annotated[str, typer.Argument(help="Skill name.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write one shared skill from standard input."""
        text = _stdin(env, source)
        data = _shared(env).set(skill, text, if_match=if_match)
        return Result("vt.bots.shared_skills.set.v1", data, f"Saved shared skill {skill}")

    @cmd(shared_skills_app, "delete", "vt.bots.shared_skills.delete.v1", group="bots shared-skills")
    def bots_shared_skills_delete(
        env: Env, skill: Annotated[str, typer.Argument(help="Skill name.")]
    ) -> Result:
        """Delete one shared skill."""
        data = _shared(env).delete(skill)
        return Result("vt.bots.shared_skills.delete.v1", data, f"Deleted shared skill {skill}")

    @cmd(
        shared_skills_app,
        "request",
        "vt.bots.shared_skills.request.v1",
        group="bots shared-skills",
    )
    def bots_shared_skills_request(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id that asks.")],
        skill: Annotated[str, typer.Argument(help="Own skill of the bot to share.")],
        delete: Annotated[
            bool, typer.Option("--delete", help="Ask to delete the shared skill instead.")
        ] = False,
    ) -> Result:
        """Ask the person to share a bot's own skill with every bot, or to delete a shared one."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.share_requests import ShareRequests

        asks = ShareRequests(_services(env).store)
        command = "bots shared-skills request"
        with authorized(env.settings.home, command, bot_id, "self-or-member"):
            data = asks.request(bot_id, skill, delete=delete)
        return Result(
            "vt.bots.shared_skills.request.v1",
            data,
            f"Asked to {data['action']} shared skill {skill} (request {data['id']})",
        )

    @cmd(
        shared_skills_app,
        "pending",
        "vt.bots.shared_skills.pending.v1",
        group="bots shared-skills",
    )
    def bots_shared_skills_pending(
        env: Env,
        bot_id: Annotated[
            str | None, typer.Option("--bot", help="Only the requests of this bot.")
        ] = None,
    ) -> Result:
        """List the share requests that wait for an answer, each with the text it would share."""
        from vector_trading.services.bots.share_requests import ShareRequests

        data = ShareRequests(_services(env).store).pending(bot_id)
        table = render.table(
            data["items"],
            [
                ("id", "ID", "l"),
                ("bot_id", "Bot", "l"),
                ("action", "Action", "l"),
                ("skill", "Skill", "l"),
                ("requested_at", "Requested", "l"),
            ],
        )
        return Result("vt.bots.shared_skills.pending.v1", data, table)

    def _answer(env: Env, request_id: str, approve: bool) -> Result:
        from vector_trading.services.bots.share_requests import ShareRequests

        data = ShareRequests(_services(env).store).answer(request_id, approve=approve)
        word = "Approved" if approve else "Denied"
        return Result(
            "vt.bots.shared_skills.answer.v1",
            data,
            f"{word} request {request_id}: {data['action']} shared skill {data['skill']}",
        )

    @cmd(
        shared_skills_app,
        "approve",
        "vt.bots.shared_skills.answer.v1",
        group="bots shared-skills",
    )
    def bots_shared_skills_approve(
        env: Env, request_id: Annotated[str, typer.Argument(help="Share request id.")]
    ) -> Result:
        """Approve a share request: write or delete the shared skill as it was asked."""
        return _answer(env, request_id, True)

    @cmd(
        shared_skills_app,
        "deny",
        "vt.bots.shared_skills.answer.v1",
        group="bots shared-skills",
    )
    def bots_shared_skills_deny(
        env: Env, request_id: Annotated[str, typer.Argument(help="Share request id.")]
    ) -> Result:
        """Deny a share request: the shared skills stay as they are."""
        return _answer(env, request_id, False)

    # -- memory -------------------------------------------------------------------------------

    @cmd(memory_app, "list", "vt.bots.memory.list.v1", group="bots memory")
    def bots_memory_list(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """List the memory files of a bot."""
        data = _content(env).memory_list(bot_id)
        rows = [
            {
                "file": item["file"],
                "bytes": item["bytes"],
                "updated_at": item["updated_at"],
            }
            for item in data["items"]
        ]
        table = render.table(
            rows,
            [
                ("file", "File", "l"),
                ("bytes", "Bytes", "r"),
                ("updated_at", "Updated", "l"),
            ],
        )
        return Result("vt.bots.memory.list.v1", data, table)

    @cmd(memory_app, "show", "vt.bots.memory.show.v1", group="bots memory")
    def bots_memory_show(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        file: Annotated[
            str, typer.Argument(help="Memory file (default: MEMORY.md).")
        ] = "MEMORY.md",
    ) -> Result:
        """Show one memory file of a bot."""
        data = _content(env).memory_show(bot_id, file)
        return Result("vt.bots.memory.show.v1", data, data["text"])

    @cmd(memory_app, "set", "vt.bots.memory.set.v1", group="bots memory")
    def bots_memory_set(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        file: Annotated[str, typer.Argument(help="Memory file name.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write one memory file of a bot from standard input."""
        from vector_trading.services.bots.authority import authorized

        text = _stdin(env, source)
        content = _content(env)
        with authorized(env.settings.home, "bots memory set", bot_id, "self-or-member"):
            data = content.memory_set(bot_id, file, text, if_match=if_match)
        return Result("vt.bots.memory.set.v1", data, f"Saved memory/{file} of {bot_id}")

    @cmd(memory_app, "append", "vt.bots.memory.append.v1", group="bots memory")
    def bots_memory_append(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        text: Annotated[str, typer.Argument(help="The note (one line).")],
        file: Annotated[
            str, typer.Option("--file", help="Memory file to append to (default: MEMORY.md).")
        ] = "MEMORY.md",
    ) -> Result:
        """Append one dated note to a memory file of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots memory append", bot_id, "self-or-member"):
            data = content.memory_append(bot_id, text, file=file)
        return Result("vt.bots.memory.append.v1", data, data["line"])

    @cmd(memory_app, "delete", "vt.bots.memory.delete.v1", group="bots memory")
    def bots_memory_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        file: Annotated[str, typer.Argument(help="Memory file name.")],
    ) -> Result:
        """Delete one memory file of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots memory delete", bot_id, "self-or-member"):
            data = content.memory_delete(bot_id, file)
        return Result("vt.bots.memory.delete.v1", data, f"Deleted memory/{file}")

    # -- files --------------------------------------------------------------------------------

    @cmd(files_app, "list", "vt.bots.files.list.v1", group="bots files")
    def bots_files_list(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        path: Annotated[str, typer.Option("--path", help="Directory below files/ to list.")] = "",
    ) -> Result:
        """List one level of the files of a bot."""
        data = _content(env).files_list(bot_id, path)
        rows = [
            {
                "name": item["name"],
                "path": item["path"],
                "type": item["type"],
                "bytes": item["bytes"],
                "updated_at": item["updated_at"],
            }
            for item in data["items"]
        ]
        table = render.table(
            rows,
            [
                ("name", "Name", "l"),
                ("path", "Path", "l"),
                ("type", "Type", "l"),
                ("bytes", "Bytes", "r"),
                ("updated_at", "Updated", "l"),
            ],
        )
        return Result("vt.bots.files.list.v1", data, table)

    @cmd(files_app, "read", "vt.bots.files.read.v1", group="bots files")
    def bots_files_read(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        path: Annotated[str, typer.Argument(help="Path below files/.")],
        base64: Annotated[bool, typer.Option("--base64", help="Read the file as base64.")] = False,
    ) -> Result:
        """Read one file of a bot."""
        data = _content(env).files_read(bot_id, path, base64=base64)
        return Result("vt.bots.files.read.v1", data, data["content"])

    @cmd(files_app, "write", "vt.bots.files.write.v1", group="bots files")
    def bots_files_write(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        path: Annotated[str, typer.Argument(help="Path below files/.")],
        source: Annotated[str, typer.Argument(help="Content ('-' reads standard input).")],
        base64: Annotated[bool, typer.Option("--base64", help="The content is base64.")] = False,
        if_match: Annotated[
            str | None, typer.Option("--if-match", help="Refuse if the file changed.")
        ] = None,
    ) -> Result:
        """Write one file of a bot from standard input."""
        from vector_trading.services.bots.authority import authorized

        content = _stdin(env, source)
        service = _content(env)
        with authorized(env.settings.home, "bots files write", bot_id, "self-or-member"):
            data = service.files_write(bot_id, path, content, base64=base64, if_match=if_match)
        return Result("vt.bots.files.write.v1", data, f"Saved files/{path} of {bot_id}")

    @cmd(files_app, "delete", "vt.bots.files.delete.v1", group="bots files")
    def bots_files_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        path: Annotated[str, typer.Argument(help="Path below files/.")],
        recursive: Annotated[
            bool, typer.Option("--recursive", help="Delete a directory with everything in it.")
        ] = False,
    ) -> Result:
        """Delete one file or directory of a bot."""
        from vector_trading.services.bots.authority import authorized

        content = _content(env)
        with authorized(env.settings.home, "bots files delete", bot_id, "self-or-member"):
            data = content.files_delete(bot_id, path, recursive=recursive)
        return Result("vt.bots.files.delete.v1", data, f"Deleted files/{path}")

    # -- audit --------------------------------------------------------------------------------

    @cmd(bots_app, "audit", "vt.bots.audit.v1", group="bots")
    def bots_audit(
        env: Env,
        limit: Annotated[
            int, typer.Option("--limit", help="How many lines to read (1 to 1000).")
        ] = 100,
        actor: Annotated[
            str | None, typer.Option("--actor", help="Only the lines of this actor.")
        ] = None,
        target: Annotated[
            str | None, typer.Option("--target", help="Only the lines of this bot or department.")
        ] = None,
    ) -> Result:
        """Show the audit log of the bots, newest lines first."""
        from vector_trading.services.bots.errors import BotInvalid

        if not 1 <= limit <= MAX_AUDIT_LINES:
            raise BotInvalid(
                f"the limit must be between 1 and {MAX_AUDIT_LINES} lines",
                reason="limit",
                limit="audit_lines",
            )
        store = _services(env).store
        items = store.audit.read(limit=limit, actor=actor, target=target)
        rows = [
            {
                "ts": item.get("ts"),
                "actor": item.get("actor"),
                "origin": item.get("origin"),
                "command": item.get("command"),
                "target": item.get("target"),
                "result": "ok" if item.get("ok") else item.get("code"),
            }
            for item in items
        ]
        table = render.table(
            rows,
            [
                ("ts", "Time", "l"),
                ("actor", "Actor", "l"),
                ("origin", "Origin", "l"),
                ("command", "Command", "l"),
                ("target", "Target", "l"),
                ("result", "Result", "l"),
            ],
        )
        return Result("vt.bots.audit.v1", {"items": items, "total": len(items)}, table)

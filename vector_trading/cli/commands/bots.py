"""``bots`` commands: the bots of a home, their content and their audit log (Spec 31 section 7.3).

Every command builds the store of the home, creates the Father when it is missing and then
works on the bot directories. Writes read their content from standard input (the positional
``-``), so the shell never carries the text of an instruction, a note or a file in the argv.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects, so an optional positional stays a positional.
"""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.services.bots.content import BotContent
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotForbidden, BotInvalid, DepartmentNotFound
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import UNSET, BotStore

bots_app = typer.Typer(
    help="Bots: named agents that work in their own directory.", no_args_is_help=True
)
agent_app = typer.Typer(help="The instructions of a bot (AGENT.md).", no_args_is_help=True)
skills_app = typer.Typer(help="The skills of a bot.", no_args_is_help=True)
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


class _DepartmentsPort:
    """The departments the store reads and changes (Spec 31 section 8).

    ``BotStore`` calls ``add_member`` and ``remove_bot`` while it holds the bots lock, and
    ``Departments`` takes that same lock for its own writes. The port therefore collects the
    change and the command applies it once the store has released the lock.
    """

    def __init__(self, departments: Departments) -> None:
        self.departments = departments
        self._pending: list[tuple[str, str, str | None]] = []

    def exists(self, department_id: str) -> bool:
        """Whether a department with that id exists."""
        return self.departments.exists(department_id)

    def department_of(self, bot_id: str) -> tuple[str | None, bool]:
        """The department of a bot and whether the bot is its head."""
        return self.departments.department_of(bot_id)

    def add_member(self, department_id: str, bot_id: str) -> None:
        """Collect the change; it is applied when the store released the lock."""
        self._pending.append(("add", department_id, bot_id))

    def remove_bot(self, bot_id: str) -> None:
        """Collect the change; it is applied when the store released the lock."""
        self._pending.append(("remove", bot_id, None))

    def apply(self) -> None:
        """Apply the collected changes; the bots lock is free now."""
        pending, self._pending = self._pending, []
        for kind, first, second in pending:
            if kind == "add" and second is not None:
                self.departments.add_member(first, second)
            else:
                self.departments.remove_bot(first)


@dataclass
class _Services:
    """The store, the departments and the port of one home."""

    store: BotStore
    departments: Departments
    port: _DepartmentsPort


def _services(env: Env) -> _Services:
    """The services of the home of this call, with the Father in place."""
    home = env.settings.home
    departments = Departments(bots_root(home), _clock)
    port = _DepartmentsPort(departments)
    store = BotStore(
        home,
        _clock,
        departments=port,
        actor=_actor(),
        origin=_origin(env),
    )
    store.ensure_father()
    return _Services(store=store, departments=departments, port=port)


def _content(env: Env) -> BotContent:
    """The content service of the home of this call."""
    return BotContent(_services(env).store)


def _stdin(env: Env, marker: str) -> str:
    """The content of a write: standard input when the positional is ``-``."""
    if marker != "-":
        raise BotInvalid("the content is read from standard input", reason="stdin")
    return env.stdin_text()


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


def add(app: typer.Typer) -> None:
    """Register the ``bots`` commands."""
    app.add_typer(bots_app, name="bots")
    bots_app.add_typer(agent_app, name="agent")
    bots_app.add_typer(skills_app, name="skills")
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
        if department is not None and unassigned:
            raise BotInvalid("use either --department or --unassigned, not both", reason="options")
        services = _services(env)
        infos = {info["id"]: info for info in services.store.list()}
        content = services.departments.load()
        members = {member for dept in content.departments for member in dept.members}
        rest = [bot_id for bot_id in sorted(infos) if bot_id != "father" and bot_id not in members]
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
        rows = [
            {
                "id": info["id"],
                "name": info["name"],
                "department": info["department"],
                "harness": info["harness"]["name"],
                "model": info["harness"]["model"],
                "enabled": info["enabled"],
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
        info = store.info(store.get(bot_id))
        return Result("vt.bots.show.v1", info, _bot_record(info))

    # -- create -------------------------------------------------------------------------------

    @cmd(bots_app, "create", "vt.bots.create.v1", group="bots")
    def bots_create(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Id of the new bot.")],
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
            str, typer.Option("--platform-access", help="Read-only platform access: read or none.")
        ] = "read",
        extra_args: Annotated[
            list[str] | None, typer.Option("--arg", help="Extra harness argument (repeat).")
        ] = None,
    ) -> Result:
        """Create a bot with its directory, its instructions and its memory index."""
        services = _services(env)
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
        )
        # The store asked for the membership while it held the lock; apply it now.
        services.port.apply()
        info = services.store.info(services.store.get(bot_id))
        return Result("vt.bots.create.v1", info, _bot_record(info))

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
        """Change the configuration of a bot."""
        store = _services(env).store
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
        info = _services(env).store.set_enabled(bot_id, True)
        return Result("vt.bots.state.v1", info, f"Bot {info['id']} is enabled")

    @cmd(bots_app, "disable", "vt.bots.state.v1", group="bots")
    def bots_disable(env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]) -> Result:
        """Disable a bot."""
        info = _services(env).store.set_enabled(bot_id, False)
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
        services = _services(env)
        # The bot leaves its department first, then its directory goes to the trash.
        services.departments.remove_bot(bot_id)
        outcome = services.store.delete(bot_id, purge=purge)
        services.port.apply()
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
        if department is not None and unassigned:
            raise BotInvalid("use either --department or --unassigned, not both", reason="options")
        if department is None and not unassigned:
            raise BotInvalid("use either --department or --unassigned", reason="options")
        if position is not None and department is None:
            raise BotInvalid("--position needs --department", reason="options")
        services = _services(env)
        store = services.store
        bot = store.get(bot_id)
        if bot.kind == "father":
            raise BotForbidden("the Father cannot be moved", reason="father")
        outcome = services.departments.move_bot(
            bot_id, None if unassigned else department, position
        )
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
        """Show the instructions of a bot (AGENT.md)."""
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
        text = _stdin(env, source)
        data = _content(env).agent_set(bot_id, text, if_match=if_match)
        return Result(
            "vt.bots.agent.set.v1", data, f"Saved AGENT.md of {bot_id} ({data['bytes']} bytes)"
        )

    @cmd(agent_app, "reset", "vt.bots.agent.set.v1", group="bots agent")
    def bots_agent_reset(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """Write the default instructions of a bot."""
        data = _content(env).agent_reset(bot_id)
        return Result(
            "vt.bots.agent.set.v1", data, f"Saved AGENT.md of {bot_id} ({data['bytes']} bytes)"
        )

    # -- skills -------------------------------------------------------------------------------

    @cmd(skills_app, "list", "vt.bots.skills.list.v1", group="bots skills")
    def bots_skills_list(
        env: Env, bot_id: Annotated[str, typer.Argument(help="Bot id.")]
    ) -> Result:
        """List the skills of a bot."""
        data = _content(env).skills_list(bot_id)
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
        text = _stdin(env, source)
        data = _content(env).skills_set(bot_id, skill, text, if_match=if_match)
        return Result("vt.bots.skills.set.v1", data, f"Saved skill {skill} of {bot_id}")

    @cmd(skills_app, "delete", "vt.bots.skills.delete.v1", group="bots skills")
    def bots_skills_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        skill: Annotated[str, typer.Argument(help="Skill name.")],
    ) -> Result:
        """Delete one skill of a bot."""
        data = _content(env).skills_delete(bot_id, skill)
        return Result("vt.bots.skills.delete.v1", data, f"Deleted skill {skill} of {bot_id}")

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
        text = _stdin(env, source)
        data = _content(env).memory_set(bot_id, file, text, if_match=if_match)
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
        data = _content(env).memory_append(bot_id, text, file=file)
        return Result("vt.bots.memory.append.v1", data, data["line"])

    @cmd(memory_app, "delete", "vt.bots.memory.delete.v1", group="bots memory")
    def bots_memory_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        file: Annotated[str, typer.Argument(help="Memory file name.")],
    ) -> Result:
        """Delete one memory file of a bot."""
        data = _content(env).memory_delete(bot_id, file)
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
        content = _stdin(env, source)
        data = _content(env).files_write(bot_id, path, content, base64=base64, if_match=if_match)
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
        data = _content(env).files_delete(bot_id, path, recursive=recursive)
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

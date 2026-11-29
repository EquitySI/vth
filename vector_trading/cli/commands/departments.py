"""``departments`` commands: the groups of bots (Spec 31 section 7.4)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

departments_app = typer.Typer(help="Departments: the groups of bots.", no_args_is_help=True)

if TYPE_CHECKING:
    from vector_trading.services.bots.departments import Department, Departments

__all__ = ["add"]


def _service(env: Env) -> Departments:
    """The departments of the home of this call."""
    from vector_trading.services.bots.departments import Departments
    from vector_trading.services.bots.paths import bots_root

    return Departments(bots_root(env.settings.home), lambda: datetime.now(UTC))


def _record(dept: Department) -> str:
    """The text form of one department."""
    return render.record(
        [
            ("id", dept.id),
            ("name", dept.name),
            ("description", dept.description),
            ("head", dept.head),
            ("members", ", ".join(dept.members)),
            ("position", dept.position),
            ("created_at", dept.created_at),
            ("updated_at", dept.updated_at),
        ]
    )


def add(app: typer.Typer) -> None:
    """Register the ``departments`` commands."""
    app.add_typer(departments_app, name="departments")

    # -- list ---------------------------------------------------------------------------------

    @cmd(departments_app, "list", "vt.departments.list.v1", group="departments")
    def departments_list(env: Env) -> Result:
        """List the departments and the bots in no department."""
        service = _service(env)
        content = service.load()
        items = [dept.to_dict() for dept in content.departments]
        rows = [
            {
                "id": dept.id,
                "name": dept.name,
                "head": dept.head,
                "members": ", ".join(dept.members),
            }
            for dept in content.departments
        ]
        table = render.table(
            rows,
            [
                ("id", "ID", "l"),
                ("name", "Name", "l"),
                ("head", "Head", "l"),
                ("members", "Bots", "l"),
            ],
        )
        return Result(
            "vt.departments.list.v1",
            {"items": items, "unassigned": content.unassigned},
            table,
            warnings=content.warnings,
        )

    # -- show ---------------------------------------------------------------------------------

    @cmd(departments_app, "show", "vt.departments.show.v1", group="departments")
    def departments_show(
        env: Env,
        department_id: Annotated[str, typer.Argument(help="Department id.")],
    ) -> Result:
        """Show one department and its members."""
        from vector_trading.services.bots.errors import DepartmentNotFound

        service = _service(env)
        content = service.load()
        dept = next((d for d in content.departments if d.id == department_id), None)
        if dept is None:
            raise DepartmentNotFound(f"department '{department_id}' not found")
        return Result(
            "vt.departments.show.v1", dept.to_dict(), _record(dept), warnings=content.warnings
        )

    # -- create -------------------------------------------------------------------------------

    @cmd(departments_app, "create", "vt.departments.create.v1", group="departments")
    def departments_create(
        env: Env,
        department_id: Annotated[str, typer.Argument(help="Department id.")],
        name: Annotated[
            str | None, typer.Option("--name", help="Display name (default: from the id).")
        ] = None,
        description: Annotated[
            str, typer.Option("--description", help="What the department is for.")
        ] = "",
        position: Annotated[
            int | None, typer.Option("--position", help="Index in the display order.")
        ] = None,
    ) -> Result:
        """Create a department."""
        dept = _service(env).create(
            department_id, name=name, description=description, position=position
        )
        return Result("vt.departments.create.v1", dept.to_dict(), _record(dept))

    # -- edit ---------------------------------------------------------------------------------

    @cmd(departments_app, "edit", "vt.departments.edit.v1", group="departments")
    def departments_edit(
        env: Env,
        department_id: Annotated[str, typer.Argument(help="Department id.")],
        name: Annotated[str | None, typer.Option("--name", help="New display name.")] = None,
        description: Annotated[
            str | None, typer.Option("--description", help="New description.")
        ] = None,
        head: Annotated[
            str | None, typer.Option("--head", help="The member that leads the department.")
        ] = None,
        clear_head: Annotated[
            bool, typer.Option("--clear-head", help="Remove the head of the department.")
        ] = False,
        position: Annotated[
            int | None, typer.Option("--position", help="Index in the display order.")
        ] = None,
    ) -> Result:
        """Change the name, the description, the head or the order of a department."""
        dept = _service(env).edit(
            department_id,
            name=name,
            description=description,
            head=head,
            clear_head=clear_head,
            position=position,
        )
        return Result("vt.departments.edit.v1", dept.to_dict(), _record(dept))

    # -- delete -------------------------------------------------------------------------------

    @cmd(departments_app, "delete", "vt.departments.delete.v1", group="departments")
    def departments_delete(
        env: Env,
        department_id: Annotated[str, typer.Argument(help="Department id.")],
        move_to: Annotated[
            str | None,
            typer.Option("--move-to", help="Department the members move to."),
        ] = None,
        force: Annotated[
            bool, typer.Option("--force", help="Delete even with members; they are unassigned.")
        ] = False,
    ) -> Result:
        """Delete a department."""
        outcome = _service(env).delete(department_id, move_to=move_to, force=force)
        data: dict[str, Any] = {
            "id": outcome.id,
            "deleted": True,
            "moved_to": outcome.moved_to,
            "unassigned": outcome.unassigned,
        }
        text = f"Deleted department {outcome.id}"
        return Result("vt.departments.delete.v1", data, text)

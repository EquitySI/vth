"""The plain text of the ``plugins`` commands (``render`` tables and records), apart from the
commands themselves (``plugins.py``)."""

from typing import Any

from vector_trading.cli import render

__all__ = [
    "_js_change_text",
    "_js_list_text",
    "_list_text",
    "_migrate_text",
    "_outdated_text",
    "_reviews_text",
    "_source_text",
    "_state_text",
    "_versions_text",
]


def _source_text(source: dict[str, Any] | None) -> str | None:
    if source is None:
        return None
    if source["kind"] == "git":
        commit = source.get("commit") or "?"
        where = f" ({source['folder']})" if source.get("folder") else ""
        return f"git {source['url']} at {commit[:12]}{where}"
    if source["kind"] == "catalog":
        return f"catalog {source['id']} {source['url']}"
    if source["kind"] == "folder":
        editable = " (editable)" if source.get("editable") else ""
        return f"folder {source['path']}{editable}"
    return str(source.get("url") or "other")


def _latest_text(item: dict[str, Any]) -> str:
    latest = item.get("latest")
    if latest is None:
        return ""
    return f"{latest} (update)" if item.get("update_available") else str(latest)


def _id_text(item: dict[str, Any]) -> str:
    """The full id of a ``list`` item: ``<owner>.<slug>`` of a package (its name when it has no
    owner), ``<owner>/<name>`` of any other."""
    if item["group"] is None:
        return str(item["name"])
    return f"{item['owner']}.{item['slug']}" if item["owner"] else str(item["name"])


def _list_text(data: dict[str, Any]) -> str:
    rows = [
        {
            **item,
            "id": _id_text(item),
            "source": _source_text(item["source"]),
            "latest": _latest_text(item),
            "pin": "pinned" if item.get("pinned") else "",
        }
        for item in data["items"]
    ]
    table = render.table(
        rows,
        [
            ("display_name", "Name", "l"),
            ("id", "Id", "l"),
            ("kind", "Kind", "l"),
            ("tier", "Tier", "l"),
            ("status", "Status", "l"),
            ("version", "Version", "l"),
            ("latest", "Latest", "l"),
            ("pin", "Pin", "l"),
            ("source", "Source", "l"),
            ("provides", "Provides", "l"),
        ],
    )
    errors = [f"{item['display_name']}: {item['error']}" for item in data["items"] if item["error"]]
    yanked = [
        f"{item['display_name']} {item['version']} is yanked in the catalog: install another "
        "version"
        for item in data["items"]
        if item.get("yanked")
    ]
    return render.join(table, "\n".join(errors), "\n".join(yanked), _pages_text())


def _pages_text() -> str:
    """The line that says where the installed pages are, which ``plugins list`` leaves out; it is
    of the text alone, so the pages are counted here. Empty when there are none."""
    from vector_trading.services import plugin_js

    count = len(plugin_js.js_list()["items"])
    if not count:
        return ""
    pages = "1 page is" if count == 1 else f"{count} pages are"
    return f"{pages} installed: vth plugins js-list"


def _state_text(state: dict[str, Any] | None) -> str | None:
    if state is None:
        return None
    commit = state.get("commit")
    return f"{state['version']} at {commit}" if commit else str(state["version"])


def _js_list_text(data: dict[str, Any]) -> str:
    rows = [
        {
            **item,
            "id": plugin["plugin_id"],
            "source": _source_text(item["source"]),
            "pin": "pinned" if plugin["pinned"] else "",
        }
        for item, plugin in zip(data["items"], data["installed"], strict=True)
    ]
    table = render.table(
        rows,
        [
            ("display_name", "Name", "l"),
            ("id", "Id", "l"),
            ("tier", "Tier", "l"),
            ("title", "Title", "l"),
            ("version", "Version", "l"),
            ("pin", "Pin", "l"),
            ("status", "Status", "l"),
            ("source", "Source", "l"),
        ],
    )
    errors = [f"{item['display_name']}: {item['error']}" for item in data["items"] if item["error"]]
    return render.join(table, "\n".join(errors), _reviews_text(data["reviews"]))


def _reviews_text(reviews: list[dict[str, Any]]) -> str:
    """The dry runs kept for a decision: what was checked and what stops the install."""
    if not reviews:
        return ""
    rows = [
        {
            "name": review["plugin_id"],
            "version": review["manifest"]["version"],
            "commit": review["commit"][:12] or "-",
            "files": review["checks"]["files"],
            "problems": len(review["problems"]),
        }
        for review in reviews
    ]
    table = render.table(
        rows,
        [
            ("name", "Dry run of", "l"),
            ("version", "Version", "l"),
            ("commit", "Commit", "l"),
            ("files", "Files", "r"),
            ("problems", "Problems", "r"),
        ],
    )
    notes = [
        f"{review['plugin_id']}: {problem}" for review in reviews for problem in review["problems"]
    ]
    return render.join(table, "\n".join(notes))


def _js_change_text(data: dict[str, Any]) -> str:
    if "items" in data:
        return render.join(*(_js_change_text(item) for item in data["items"])) or (
            "Nothing to update."
        )
    block = render.record(
        [
            ("action", data["action"]),
            ("name", data.get("display_name", data["name"])),
            ("status", data["status"]),
            ("before", _state_text(data["before"])),
            ("after", _state_text(data["after"])),
            ("pruned", ", ".join(data.get("pruned") or []) or None),
            ("error", data.get("error")),
        ]
    )
    if data["status"] == "dry_run":
        note = "Dry run: nothing was installed."
    elif data["status"] == "needs_accept":
        note = "Nothing was changed: run it again with --accept-changes to take this update."
    else:
        note = ""
    return render.join(block, note)


def _versions_text(data: dict[str, Any]) -> str:
    block = render.record(
        [
            ("name", data.get("display_name", data["name"])),
            ("id", data["name"]),
            ("source", data["source"]),
            ("revision", data["revision"]),
            ("latest", data["latest"]),
        ]
    )
    rows = [{**row, "note": "yanked" if row["yanked"] else ""} for row in data["versions"]]
    table = render.table(
        rows,
        [
            ("version", "Version", "l"),
            ("installed", "Installed", "l"),
            ("current", "Current", "l"),
            ("note", "", "l"),
        ],
    )
    return render.join(block, table)


def _outdated_text(data: dict[str, Any]) -> str:
    sources = render.table(
        data["sources"],
        [
            ("id", "Source", "l"),
            ("revision", "Revision", "l"),
            ("status", "Status", "l"),
            ("error", "Error", "l"),
        ],
    )
    rows = [
        {
            **row,
            "state": "yanked" if row["yanked"] else ("update" if row["update_available"] else ""),
        }
        for row in data["items"]
    ]
    items = render.table(
        rows,
        [
            ("display_name", "Name", "l"),
            ("name", "Id", "l"),
            ("current", "Current", "l"),
            ("latest", "Latest", "l"),
            ("pinned", "Pinned", "l"),
            ("state", "", "l"),
            ("adds_permission", "+Permission", "l"),
            ("adds_host", "+Host", "l"),
        ],
    )
    return render.join(f"checked at {data['checked_at']}", sources, items)


def _migrate_text(data: dict[str, Any]) -> str:
    rows = [
        {"kind": row["kind"], "file": row["file"], "action": action, "where": row["to"]}
        for action, key in (("moved", "moved"), ("kept", "kept"))
        for row in data[key]
    ]
    table = (
        render.table(
            rows,
            [
                ("kind", "Kind", "l"),
                ("file", "File", "l"),
                ("action", "Action", "l"),
                ("where", "Folder of the kind", "l"),
            ],
        )
        if rows
        else ""
    )
    pins = data["pins"]
    record = render.record(
        [
            ("status", data["status"]),
            ("pins", pins["schema"]),
            ("pins sorted", ", ".join(pins["sorted"]) or None),
            ("pins unplaced", ", ".join(pins["unplaced"]) or None),
        ]
    )
    return render.join(table, record)

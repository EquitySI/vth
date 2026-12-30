"""The files of a stored message: what went out with a question, and whether it is still there.

``chat send`` stores with a question the list its ``start`` event carries, in
``messages.files_json``: the name, kind, type, size and hash of each file, never its content or its
path. ``chat sessions show`` gives the list back as ``attachments``, each file with ``present``.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import stat
from pathlib import Path
from typing import Any

from vector_trading.services.chat.files import ChatFileError, _folder

__all__ = ["session_attachments"]


def _sizes(home: Path, session_id: str) -> dict[str, int]:
    """The size of each plain file of the session's ``attached`` folder; {} when it is no folder."""
    try:
        folder = _folder(home, session_id, "attached", create=False)
        if folder is None:
            return {}
        entries = [(e.name, e.stat(follow_symlinks=False)) for e in os.scandir(folder)]
    except (ChatFileError, OSError):
        return {}
    return {name: info.st_size for name, info in entries if stat.S_ISREG(info.st_mode)}


def _files(raw: str) -> list[dict[str, Any]] | None:
    """The stored list; ``None`` for a record that is none."""
    try:
        files = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(files, list) or not all(isinstance(item, dict) for item in files):
        return None
    return files


def session_attachments(
    home: Path, db_path: Path, session_id: str
) -> dict[str, list[dict[str, Any]] | None]:
    """The files of each message of a session, by the message's id; ``None`` for one stored without
    a list (an answer, or a message from before vth kept it).

    ``present`` says whether the session's folder still has a plain file of that name and size. The
    name is looked up in the folder's own listing, so a changed record never reaches another folder.
    """
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        rows = conn.execute(
            "SELECT id, files_json FROM messages WHERE session_id = ?;", (session_id,)
        ).fetchall()
    stored = {message_id: _files(raw) if raw else None for message_id, raw in rows}
    sizes = _sizes(home, session_id) if any(stored.values()) else {}
    return {
        message_id: None
        if files is None
        else [
            {
                **item,
                "present": item.get("bytes") is not None
                and sizes.get(str(item.get("name"))) == item["bytes"],
            }
            for item in files
        ]
        for message_id, files in stored.items()
    }

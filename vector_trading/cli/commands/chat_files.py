"""``chat files add`` and ``chat pictures``: files a person attaches and pictures an agent writes.

The file comes only from standard input (``-``), never from a path, so the command reads no file
of the computer by itself. The work is in ``services/chat/files.py`` (UX11-38).
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.services.chat.files import AttachedFile
    from vector_trading.services.chat.store import Session

files_app = typer.Typer(help="Files attached to a chat session.", no_args_is_help=True)

__all__ = ["add", "chat_attachments"]

_CHUNK = 64 * 1024
_MAX_PICTURE_IDS = 20


def _stdin_chunks(env: Env, encoded: bool) -> Iterator[bytes]:
    """Standard input (or the gateway's ``stdin``) in pieces, decoded from base64 when asked."""
    from vector_trading.services.chat.files import base64_chunks

    given = env.call.stdin
    if given is not None:
        pieces = [given[at : at + _CHUNK] for at in range(0, len(given), _CHUNK)]
        if encoded:
            yield from base64_chunks(pieces)
        else:
            for piece in pieces:
                # A lone surrogate stays invalid UTF-8, so the text check refuses it.
                yield piece.encode("utf-8", "surrogatepass")
        return
    raw = iter(lambda: sys.stdin.buffer.read(_CHUNK), b"")
    if encoded:
        yield from base64_chunks(chunk.decode("ascii", "replace") for chunk in raw)
        return
    yield from raw


def _existing_session(env: Env, session_id: str) -> None:
    from vector_trading.services.chat import ChatStore, get_db_path

    if ChatStore(get_db_path(env.settings.home)).get_session(session_id) is None:
        raise ConfigError(f"Chat session '{session_id}' not found.")


def _takers() -> str:
    """The installed harnesses that take files, as the end of a sentence."""
    from vector_trading.services.chat import harness_registry

    names = harness_registry.installed_names()
    takers = [
        n for n in names if (c := harness_registry.serving(n)) is not None and c.accepts_files
    ]
    return f"; use {' or '.join(takers)}" if takers else ""


def chat_attachments(
    home: Path, existing: Session | None, names: list[str] | None, harness: str | None
) -> list[AttachedFile]:
    """The files ``chat send --file`` hands to the harness, each checked again; [] for none.

    Only a session that exists has files, and only a harness that takes files gets them.
    """
    from vector_trading.services.chat import get_driver
    from vector_trading.services.chat.files import ChatFileError, attached_files

    if not names:
        return []
    if existing is None:
        raise ChatFileError(
            "CHAT_FILE_NOT_FOUND",
            "Files go to a session that exists: add them with 'chat files add', then send.",
        )
    h_name = harness or existing.harness
    if not get_driver(h_name).accepts_files:
        raise ChatFileError(
            "CHAT_FILES_NOT_SUPPORTED",
            f"Harness '{h_name}' takes no attached files{_takers()}.",
            harness=h_name,
        )
    return attached_files(home, existing.id, names)


def add(chat_app: typer.Typer) -> None:
    chat_app.add_typer(files_app, name="files")

    @cmd(files_app, "add", "vt.chat.files.add.v1", group="chat files")
    def files_add(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
        source: Annotated[str, typer.Argument(help="'-': read the file from standard input.")],
        name: Annotated[str, typer.Option("--name", help="The file's name in the session.")],
        encoded: Annotated[
            bool, typer.Option("--base64", help="Standard input holds the file in base64.")
        ] = False,
    ) -> Result:
        """Attach a file to a chat session (at most 10 files of 10 MiB, known types only)."""
        from vector_trading.services.chat.files import add_file, attached_files

        if source != "-":
            raise ConfigError("Pass '-' and give the file on standard input.")
        _existing_session(env, session_id)
        home = env.settings.home
        item, added = add_file(home, session_id, name, _stdin_chunks(env, encoded))
        listed = [f.to_dict() for f in attached_files(home, session_id)]
        data = {"session_id": session_id, "added": added, "file": item.to_dict(), "files": listed}
        verb = "Added" if added else "Already attached:"
        text = f"{verb} {item.name} ({item.mime}, {item.bytes} bytes) to {session_id}"
        return Result("vt.chat.files.add.v1", data, text)

    @cmd(chat_app, "pictures", "vt.chat.pictures.v1", group="chat")
    def chat_pictures(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
        ids: Annotated[
            list[str] | None,
            typer.Argument(help="Picture ids (img:<id>) to serve in base64; none lists them."),
        ] = None,
    ) -> Result:
        """Pictures the session's agent wrote, as img:<id> (base64, at most 2 MiB each)."""
        from vector_trading.services.chat.files import list_pictures, read_picture

        _existing_session(env, session_id)
        home = env.settings.home
        wanted = list(dict.fromkeys(ids or []))
        if len(wanted) > _MAX_PICTURE_IDS:
            raise ConfigError(f"Ask for at most {_MAX_PICTURE_IDS} pictures at once.")
        if wanted:
            rows = [read_picture(home, session_id, picture_id) for picture_id in wanted]
        else:
            rows = list_pictures(home, session_id)
        lines = [f"{row['ref']}  {row['state']}  {row.get('bytes', '')}".rstrip() for row in rows]
        data = {"session_id": session_id, "pictures": rows}
        return Result("vt.chat.pictures.v1", data, "\n".join(lines) or "No pictures.")

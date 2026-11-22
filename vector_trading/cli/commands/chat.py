"""``chat`` commands: chat with coding agent CLI harnesses (Spec 29, Spec 28)."""

import dataclasses
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

chat_app = typer.Typer(help="Chat with coding agent CLI harnesses.", no_args_is_help=True)
harnesses_app = typer.Typer(
    help="Installed and configured agent harnesses.",
    invoke_without_command=True,
    no_args_is_help=False,
)
sessions_app = typer.Typer(help="Chat sessions and message history.", no_args_is_help=True)

__all__ = ["add"]


def _harnesses_list_impl(env: Env) -> Result:
    from vector_trading.services.chat import (
        get_config_path,
        list_harnesses,
        load_config,
    )

    cfg = load_config(get_config_path(env.settings.home))
    items = list_harnesses(cfg)
    rows = [h.to_dict() for h in items]
    table = render.table(
        rows,
        [
            ("name", "Name", "l"),
            ("display_name", "Display Name", "l"),
            ("status", "Status", "l"),
            ("version", "Version", "l"),
            ("path", "Path", "l"),
            ("default_model", "Default Model", "l"),
            ("enabled", "Enabled", "l"),
        ],
    )
    return Result("vt.chat.harnesses.v1", {"items": rows}, table)


def add(app: typer.Typer) -> None:
    app.add_typer(chat_app, name="chat")
    chat_app.add_typer(harnesses_app, name="harnesses")
    chat_app.add_typer(sessions_app, name="sessions")

    # -- harnesses list / callback -------------------------------------------------------------

    @cmd(harnesses_app, "list", "vt.chat.harnesses.v1", group="chat harnesses")
    def harnesses_list_cmd(env: Env) -> Result:
        """List all detected and configured agent harnesses."""
        return _harnesses_list_impl(env)

    @harnesses_app.callback(invoke_without_command=True)
    def harnesses_main_callback(
        ctx: typer.Context,
        json_out: Annotated[bool, typer.Option("--json", help="Print one JSON document.")] = False,
        ndjson_out: Annotated[bool, typer.Option("--ndjson", help="Print NDJSON events.")] = False,
        home: Annotated[Path | None, typer.Option("--home", help="Home directory.")] = None,
        quiet: Annotated[bool, typer.Option("--quiet", help="Quiet output.")] = False,
    ) -> Any:
        """List agent harnesses when invoked without a subcommand."""
        if ctx.invoked_subcommand is None:
            from vector_trading.cli import runner

            call = runner._CALL.get() or runner.Call()
            mode = "ndjson" if ndjson_out else "json" if json_out else call.mode
            call = dataclasses.replace(call, mode=mode, quiet=quiet or call.quiet)
            env = runner.Env(call, home, "chat harnesses")
            return runner._execute(lambda e: _harnesses_list_impl(e), env, "chat harnesses", (), {})
        return None

    # Register "chat harnesses" in registry for gateway and CLI resolution
    from vector_trading.cli.runner import REGISTRY, CommandSpec

    REGISTRY["chat harnesses"] = CommandSpec(
        "chat harnesses", "vt.chat.harnesses.v1", False, True, "List agent harnesses."
    )

    # -- harnesses set -------------------------------------------------------------------------

    @cmd(harnesses_app, "set", "vt.chat.harness_set.v1", group="chat harnesses")
    def harnesses_set(
        env: Env,
        name: Annotated[str, typer.Argument(help="Harness name (e.g. agy).")],
        path: Annotated[str | None, typer.Option("--path", "-p", help="Binary path.")] = None,
        model: Annotated[
            str | None, typer.Option("--model", "-m", help="Default model ID.")
        ] = None,
        enable: Annotated[
            bool | None,
            typer.Option("--enable/--disable", help="Enable or disable this harness."),
        ] = None,
        arg: Annotated[
            list[str] | None,
            typer.Option("--arg", "-a", help="Extra CLI flag (repeatable)."),
        ] = None,
    ) -> Result:
        """Configure binary path, model, enabled state or extra arguments for a harness."""
        from vector_trading.services.chat import get_config_path, update_harness_config

        config_path = get_config_path(env.settings.home)
        info = update_harness_config(
            config_path,
            name=name,
            path=path,
            model=model,
            enabled=enable,
            extra_args=arg,
        )
        record = render.record(list(info.to_dict().items()))
        return Result("vt.chat.harness_set.v1", info.to_dict(), record)

    # -- models --------------------------------------------------------------------------------

    @cmd(chat_app, "models", "vt.chat.models.v1", group="chat")
    def chat_models(
        env: Env,
        harness: Annotated[str, typer.Argument(help="Harness name (e.g. agy).")],
        refresh: Annotated[
            bool, typer.Option("--refresh", help="Bypass cache and query live models.")
        ] = False,
    ) -> Result:
        """List models supported by an agent harness."""
        from vector_trading.services.chat import (
            get_chat_dir,
            get_config_path,
            get_driver,
            load_config,
        )

        cfg = load_config(get_config_path(env.settings.home))
        h_cfg = cfg.harnesses.get(harness)
        driver = get_driver(harness)
        resolved_path, _ = driver.detect(configured_path=h_cfg.path if h_cfg else None)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{harness}' is not installed or detected. "
                f"Set path with: pbt chat harnesses set {harness} --path <PATH>"
            )

        cache_dir = get_chat_dir(env.settings.home)
        list_res = driver.list_models(resolved_path, refresh=refresh, cache_dir=cache_dir)
        rows: list[dict[str, Any]] = []
        for m in list_res.items:
            d = m.to_dict()
            d["source"] = list_res.source
            d["reasoning"] = ", ".join(m.reasoning_levels) if m.reasoning_levels else "-"
            rows.append(d)
        table = render.table(
            rows,
            [
                ("id", "ID", "l"),
                ("name", "Name", "l"),
                ("is_default", "Default", "l"),
                ("reasoning", "Reasoning", "l"),
                ("source", "Source", "l"),
            ],
        )
        json_data = {
            "harness": harness,
            "items": rows,
            "source": list_res.source,
            "note": list_res.note,
        }
        return Result("vt.chat.models.v1", json_data, table)

    # -- reasoning -----------------------------------------------------------------------------

    @cmd(chat_app, "reasoning", "vt.chat.reasoning.v1", group="chat")
    def chat_reasoning(
        env: Env,
        harness: Annotated[str, typer.Argument(help="Harness name (e.g. agy).")],
        model: Annotated[str | None, typer.Option("--model", "-m", help="Model ID.")] = None,
        refresh: Annotated[
            bool, typer.Option("--refresh", help="Bypass cache and query live.")
        ] = False,
    ) -> Result:
        """List reasoning levels supported by an agent harness."""
        from vector_trading.services.chat import (
            get_chat_dir,
            get_config_path,
            get_driver,
            load_config,
        )

        cfg = load_config(get_config_path(env.settings.home))
        h_cfg = cfg.harnesses.get(harness)
        driver = get_driver(harness)
        resolved_path, _ = driver.detect(configured_path=h_cfg.path if h_cfg else None)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{harness}' is not installed or detected. "
                f"Set path with: pbt chat harnesses set {harness} --path <PATH>"
            )

        cache_dir = get_chat_dir(env.settings.home)
        res = driver.reasoning_levels(
            resolved_path, model=model, refresh=refresh, cache_dir=cache_dir
        )
        rows = [{"level": lvl, "source": res.source} for lvl in res.items]
        table = render.table(
            rows,
            [
                ("level", "Reasoning Level", "l"),
                ("source", "Source", "l"),
            ],
        )
        json_data = {
            "harness": harness,
            "model": model,
            "items": list(res.items),
            "source": res.source,
            "note": res.note,
        }
        return Result("vt.chat.reasoning.v1", json_data, table)

    # -- sessions list -------------------------------------------------------------------------

    @cmd(sessions_app, "list", "vt.chat.sessions.list.v1", group="chat sessions")
    def sessions_list(
        env: Env,
        limit: Annotated[int, typer.Option("--limit", "-n", help="Max sessions to list.")] = 100,
    ) -> Result:
        """List stored chat sessions."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        sessions = store.list_sessions(limit=limit)
        rows = [s.to_dict() for s in sessions]
        table = render.table(
            rows,
            [
                ("id", "Session ID", "l"),
                ("title", "Title", "l"),
                ("harness", "Harness", "l"),
                ("model", "Model", "l"),
                ("message_count", "Messages", "r"),
                ("updated_at", "Updated (UTC)", "l"),
            ],
        )
        return Result("vt.chat.sessions.list.v1", {"items": rows}, table)

    # -- sessions show -------------------------------------------------------------------------

    @cmd(sessions_app, "show", "vt.chat.sessions.show.v1", group="chat sessions")
    def sessions_show(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
    ) -> Result:
        """Show session details and message history."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        session = store.get_session(session_id)
        if session is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")

        messages = store.get_messages(session_id)
        msg_rows = [m.to_dict() for m in messages]

        header = render.record(
            [
                ("ID", session.id),
                ("Title", session.title),
                ("Harness", session.harness),
                ("Model", session.model),
                ("Reasoning", session.reasoning or "-"),
                ("Conversation ID", session.conversation_id or "-"),
                ("Messages", session.message_count),
                ("Updated", session.updated_at),
            ]
        )
        body_parts = [header, ""]
        for m in messages:
            body_parts.append(f"[{m.created_at}] {m.role.upper()}:")
            body_parts.append(m.content)
            body_parts.append("")

        return Result(
            "vt.chat.sessions.show.v1",
            {"session": session.to_dict(), "messages": msg_rows},
            "\n".join(body_parts).strip(),
        )

    # -- sessions new --------------------------------------------------------------------------

    @cmd(sessions_app, "new", "vt.chat.sessions.new.v1", group="chat sessions")
    def sessions_new(
        env: Env,
        harness: Annotated[
            str | None, typer.Option("--harness", "-h", help="Harness to use.")
        ] = None,
        model: Annotated[str | None, typer.Option("--model", "-m", help="Model ID.")] = None,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", "-r", help="Reasoning / effort level.")
        ] = None,
        title: Annotated[str, typer.Option("--title", "-t", help="Session title.")] = "New chat",
    ) -> Result:
        """Create a new chat session."""
        from vector_trading.services.chat import (
            ChatStore,
            get_config_path,
            get_db_path,
            get_driver,
            load_config,
        )

        h_name = harness or "agy"
        cfg = load_config(get_config_path(env.settings.home))
        h_cfg = cfg.harnesses.get(h_name)
        driver = get_driver(h_name)

        selected_model = str(
            model
            or (h_cfg.default_model if h_cfg and h_cfg.default_model else "")
            or getattr(driver, "default_model", "")
        )

        store = ChatStore(get_db_path(env.settings.home))
        sess = store.create_session(
            harness=h_name,
            model=selected_model,
            title=title,
            reasoning=reasoning,
        )
        record = render.record(list(sess.to_dict().items()))
        return Result("vt.chat.sessions.new.v1", sess.to_dict(), record)

    # -- sessions rename -----------------------------------------------------------------------

    @cmd(sessions_app, "rename", "vt.chat.sessions.rename.v1", group="chat sessions")
    def sessions_rename(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
        title: Annotated[str, typer.Argument(help="New title.")],
    ) -> Result:
        """Rename an existing chat session."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        sess = store.rename_session(session_id, title)
        return Result(
            "vt.chat.sessions.rename.v1",
            sess.to_dict(),
            f"Renamed session {session_id} to '{title}'",
        )

    # -- sessions delete -----------------------------------------------------------------------

    @cmd(sessions_app, "delete", "vt.chat.sessions.delete.v1", group="chat sessions")
    def sessions_delete(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
    ) -> Result:
        """Delete a chat session and its messages."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        deleted = store.delete_session(session_id)
        if not deleted:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        return Result(
            "vt.chat.sessions.delete.v1",
            {"id": session_id, "deleted": True},
            f"Deleted session {session_id}",
        )

    # -- search --------------------------------------------------------------------------------

    @cmd(chat_app, "search", "vt.chat.search.v1", group="chat")
    def chat_search(
        env: Env,
        query: Annotated[str, typer.Argument(help="Search query text.")],
        limit: Annotated[int, typer.Option("--limit", "-n", help="Max matches.")] = 50,
    ) -> Result:
        """Search across chat sessions and messages."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        hits = store.search(query, limit=limit)
        table = render.table(
            hits,
            [
                ("session_id", "Session ID", "l"),
                ("session_title", "Session Title", "l"),
                ("role", "Role", "l"),
                ("content", "Snippet", "l"),
                ("created_at", "Date (UTC)", "l"),
            ],
        )
        return Result("vt.chat.search.v1", {"query": query, "items": hits}, table)

    # -- send ----------------------------------------------------------------------------------

    @cmd(chat_app, "send", "vt.chat.send.v1", group="chat", stream=True)
    def chat_send(
        env: Env,
        target: Annotated[
            str | None,
            typer.Argument(
                help="Session ID to continue, '--new' to create, or prompt text.",
            ),
        ] = None,
        text: Annotated[
            str | None,
            typer.Argument(
                help="Prompt text to send (use '-' to read from standard input).",
            ),
        ] = None,
        new: Annotated[bool, typer.Option("--new", help="Start a new session.")] = False,
        harness: Annotated[
            str | None, typer.Option("--harness", "-h", help="Harness to use.")
        ] = None,
        model: Annotated[
            str | None, typer.Option("--model", "-m", help="Model ID (or custom model ID).")
        ] = None,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", "-r", help="Reasoning / effort level.")
        ] = None,
    ) -> Result:
        """Send a prompt to an agent harness and stream the response."""
        from vector_trading.services.chat import (
            ChatStore,
            get_config_path,
            get_db_path,
            get_driver,
            load_config,
        )
        from vector_trading.services.chat.drivers import SendRequest

        # Resolve positional target and text arguments
        prompt_text: str
        session_id: str | None = None

        if new or target in ("--new", "new"):
            is_new = True
            fallback: str = target if target and target not in ("--new", "new") else ""
            prompt_text = text if text is not None else fallback
        elif text is not None:
            is_new = False
            session_id = target
            prompt_text = text
        elif target is not None:
            # Only one positional arg provided without --new: check if target is an existing session
            store_probe = ChatStore(get_db_path(env.settings.home))
            existing_sess = store_probe.get_session(target)
            if existing_sess is not None:
                # Target is an existing session, prompt must come from stdin
                session_id = target
                is_new = False
                prompt_text = ""
            else:
                # Target is prompt text for a new session
                is_new = True
                prompt_text = target
        else:
            is_new = True
            prompt_text = ""

        if prompt_text == "-" or not prompt_text:
            stdin_val = env.stdin_text()
            if stdin_val:
                prompt_text = stdin_val.strip()

        if not prompt_text:
            raise ConfigError("Prompt text is required (pass text or '-' for stdin).")

        store = ChatStore(get_db_path(env.settings.home))
        cfg = load_config(get_config_path(env.settings.home))

        if is_new or session_id is None:
            h_name = harness or "agy"
            driver = get_driver(h_name)
            h_cfg = cfg.harnesses.get(h_name)
            selected_model = str(
                model
                or (h_cfg.default_model if h_cfg and h_cfg.default_model else "")
                or getattr(driver, "default_model", "")
            )
            # Create title from first 6 words of prompt
            words = prompt_text.split()
            title = " ".join(words[:6]) if words else "New chat"
            sess = store.create_session(
                harness=h_name,
                model=selected_model,
                title=title,
                reasoning=reasoning,
            )
            selected_reasoning = reasoning
        else:
            sess_obj = store.get_session(session_id)
            if sess_obj is None:
                raise ConfigError(f"Chat session '{session_id}' not found.")
            sess = sess_obj
            h_name = harness or sess.harness
            driver = get_driver(h_name)
            h_cfg = cfg.harnesses.get(h_name)
            selected_model = model or sess.model
            selected_reasoning = reasoning if reasoning is not None else sess.reasoning
            if reasoning is not None and reasoning != sess.reasoning:
                sess = store.update_session(sess.id, reasoning=reasoning)

        resolved_path, _ = driver.detect(configured_path=h_cfg.path if h_cfg else None)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{h_name}' is not installed or detected. "
                f"Set path with: pbt chat harnesses set {h_name} --path <PATH>"
            )

        if h_cfg and not h_cfg.enabled:
            raise ConfigError(
                f"Harness '{h_name}' is disabled in configuration. "
                f"Enable it with: pbt chat harnesses set {h_name} --enable"
            )

        # Record user message
        store.add_message(sess.id, role="user", content=prompt_text)

        # Emit start event
        env.event("start", session=sess.to_dict())

        extra_args = h_cfg.extra_args if h_cfg else []
        req = SendRequest(
            prompt=prompt_text,
            session_id=sess.id,
            model=selected_model,
            reasoning=selected_reasoning,
            conversation_id=sess.conversation_id,
            extra_args=extra_args,
            cancel_token=env.cancel,
        )

        full_reply = ""
        conversation_id: str | None = sess.conversation_id
        usage: dict[str, Any] | None = None

        for event in driver.send(resolved_path, req):
            ev_name = event.get("event")
            if ev_name == "delta":
                delta_str = event.get("text", "")
                full_reply += delta_str
                if env.mode == "ndjson":
                    env.event("delta", text=delta_str)
            elif ev_name == "result":
                if event.get("conversation_id"):
                    conversation_id = str(event["conversation_id"])
                if event.get("usage"):
                    usage = event["usage"]
                if event.get("response") and not full_reply:
                    full_reply = str(event["response"])

        asst_msg = store.add_message(sess.id, role="assistant", content=full_reply, usage=usage)
        final_sess = store.update_session(
            sess.id,
            conversation_id=conversation_id,
            model=selected_model,
            reasoning=selected_reasoning,
        )

        result_data = {
            "session": final_sess.to_dict(),
            "message": asst_msg.to_dict(),
            "conversation_id": conversation_id,
            "usage": usage,
        }
        return Result("vt.chat.send.v1", result_data, full_reply)

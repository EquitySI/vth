"""``chat`` commands: chat with coding agent CLI harnesses (Spec 29, Spec 28)."""

import contextlib
import dataclasses
import functools
import os
import time
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

#: A model the turn names that the harness does not offer (Spec 29 section 2.3).
runner.ERROR_CODES["ModelNotOffered"] = ("MODEL_NOT_OFFERED", runner.EXIT_USER)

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
        load_turns,
    )
    from vector_trading.services.chat.default_harness import reported

    home = env.settings.home
    cfg = load_config(get_config_path(home))
    infos = list_harnesses(cfg, load_turns(home), home)
    rows = [h.to_dict() for h in infos]
    default, hint = reported(cfg, {h.name for h in infos if h.detected})
    cols = [
        ("name", "Name", "l"),
        ("display_name", "Display Name", "l"),
        ("status", "Status", "l"),
        ("version", "Version", "l"),
        ("path", "Path", "l"),
        ("default_model", "Default Model", "l"),
        ("state", "State", "l"),
        ("enabled", "Enabled", "l"),
    ]
    data = {"items": rows, "default_harness": default, "default_hint": hint}
    said = f"Default harness: {default}" if hint is None else hint
    table = render.table(rows, cols) if rows else ""
    return Result("vt.chat.harnesses.v1", data, f"{table}\n{said}".lstrip("\n"))


def _load_bot_for_new(home: Path, bot_id: str) -> Any:
    from datetime import UTC, datetime

    from vector_trading.services.bots.errors import BotForbidden
    from vector_trading.services.bots.store import BotStore

    bot_store = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bot_store.ensure_father()
    bot_obj = bot_store.get(bot_id)
    if not bot_obj.enabled:
        raise BotForbidden(
            f"bot '{bot_id}' is disabled; enable it with: vth bots enable {bot_id}",
            reason="disabled",
        )
    return bot_obj


def _load_bot_for_session(home: Path, sess: Any, bot_opt: str | None) -> Any:
    from datetime import UTC, datetime

    from vector_trading.services.bots.errors import BotForbidden, BotNotFound
    from vector_trading.services.bots.store import BotStore

    if bot_opt is not None and bot_opt != sess.bot_id:
        owner = f"bot '{sess.bot_id}'" if sess.bot_id is not None else "no bot"
        raise BotForbidden(f"session '{sess.id}' belongs to {owner}", reason="session")
    if sess.bot_id is None:
        return None
    bot_store = BotStore(home, lambda: datetime.now(UTC), departments=None)
    try:
        bot_obj = bot_store.get(sess.bot_id)
    except BotNotFound as exc:
        raise BotNotFound(f"the bot '{sess.bot_id}' of session '{sess.id}' was deleted") from exc
    if not bot_obj.enabled:
        raise BotForbidden(
            f"bot '{sess.bot_id}' is disabled; enable it with: vth bots enable {sess.bot_id}",
            reason="disabled",
        )
    return bot_obj


def _check_stored(model: str | None, reasoning: str | None) -> None:
    """Refuse a stored model or reasoning that a harness would read as a flag, before any send."""
    from vector_trading.services.chat import check_argv_value

    check_argv_value(model, "the stored model")
    check_argv_value(reasoning, "the stored reasoning")


def _resolve_new_session_params(
    cfg: Any,
    harness: str | None,
    model: str | None,
    reasoning: str | None,
    bot_obj: Any,
) -> tuple[str, Any, Any, str, str | None]:
    """The harness, model and reasoning of a new session. The one place where a harness that
    neither the person nor the bot names gets its name; a named one is taken as it is."""
    from vector_trading.services.chat import get_driver
    from vector_trading.services.chat.default_harness import chat_default, default_harness
    from vector_trading.services.chat.harness_home import driver_at_home

    own = bot_obj.harness.name if bot_obj is not None else None
    h_name = harness or own or default_harness(cfg)
    # The bot's model and reasoning go with the bot's harness. Beside a harness the person names,
    # an unset one counts as the chat default, whether or not that one is ready.
    use_bot = bot_obj is not None and (harness is None or harness == (own or chat_default(cfg)))
    h_cfg = cfg.harnesses.get(h_name)
    driver = driver_at_home(get_driver(h_name), h_cfg)
    bot_model = bot_obj.harness.model if use_bot else None
    selected_model = str(
        model
        or bot_model
        or (h_cfg.default_model if h_cfg and h_cfg.default_model else "")
        or _driver_default(driver, h_cfg)
    )
    selected_reasoning = (
        reasoning if reasoning is not None else (bot_obj.harness.reasoning if use_bot else None)
    )
    if selected_reasoning is None and h_cfg is not None and h_cfg.default_effort:
        selected_reasoning = h_cfg.default_effort
    _check_stored(selected_model, selected_reasoning)
    return h_name, driver, h_cfg, selected_model, selected_reasoning


def _driver_default(driver: Any, h_cfg: Any) -> str:
    """The default model of a harness: its own CLI's list when the program is found, else the
    constant of the driver."""
    from vector_trading.services.chat.harnesses import detect_harness

    if getattr(driver, "live_default", False):
        path, _ = detect_harness(driver, h_cfg)
        if path:
            return str(driver.default_model_for(path))
    return str(getattr(driver, "default_model", ""))


def _home_context(home: Path, bot_id: str) -> tuple[Any, Any]:
    """The bot and the defaults of its Home session; a disabled bot still has a Home to show."""
    from datetime import UTC, datetime

    from vector_trading.services.bots.store import BotStore
    from vector_trading.services.chat import get_config_path, load_config
    from vector_trading.services.chat.store import HomeDefaults

    bot_store = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bot_store.ensure_father()
    bot_obj = bot_store.get(bot_id)
    cfg = load_config(get_config_path(home))
    h_name, _driver, _h_cfg, model, reasoning = _resolve_new_session_params(
        cfg, None, None, None, bot_obj
    )
    return bot_obj, HomeDefaults(harness=h_name, model=model, reasoning=reasoning)


def _apply_harness(
    home: Path,
    store: Any,
    sess: Any,
    harness: str | None,
    model: str | None,
    reasoning: str | None,
) -> tuple[Any, bool]:
    """Store a harness, model or reasoning change of an existing session; no change writes nothing.

    A new harness takes the model and reasoning of its own defaults unless they are given: a model
    of one harness is not valid for another.
    """
    from datetime import UTC, datetime

    from vector_trading.services.bots.errors import BotNotFound
    from vector_trading.services.bots.store import BotStore
    from vector_trading.services.chat import get_config_path, load_config

    h_name = harness or sess.harness
    if h_name != sess.harness:
        bot_obj = None
        if sess.bot_id is not None:
            try:
                bot_obj = BotStore(home, lambda: datetime.now(UTC), departments=None).get(
                    sess.bot_id
                )
            except BotNotFound:
                bot_obj = None
        cfg = load_config(get_config_path(home))
        _, _driver, _h_cfg, new_model, new_reasoning = _resolve_new_session_params(
            cfg, h_name, model, reasoning, bot_obj
        )
    else:
        new_model = model or sess.model
        new_reasoning = reasoning if reasoning is not None else sess.reasoning
        _check_stored(new_model, new_reasoning)
    if (h_name, new_model, new_reasoning) == (sess.harness, sess.model, sess.reasoning):
        return sess, False
    changed, reset = store.set_session_harness(sess.id, h_name, new_model, new_reasoning)
    return changed, bool(reset)


def _record_failure(home: Path, harness: str, binary_path: str, exc: Exception) -> str:
    """Store a failed turn: the error's code and a vth sentence, never the error's text.

    Returns the text of the reply that tells the person the turn failed.
    """
    from vector_trading.cli.runner import error_info
    from vector_trading.errors import VectorTradingError
    from vector_trading.services.chat import failed_reply, record_turn, turn_message

    if isinstance(exc, VectorTradingError):
        code = error_info(exc)[0]["code"]
        text = str(exc).split("\n", 1)[0]
        message = turn_message(harness, text, binary_path)
    else:
        code, text, message = "INTERNAL", "", None
    record_turn(home, harness, False, code, message)
    return failed_reply(harness, text, code, binary_path)


def _tell_turn(env: Env, session: Any, failed: bool, seconds: float) -> None:
    """The one row of a turn in the activity list (Spec 30 section 14.14): it failed, or it ran for
    a minute or more. A turn that waits for a confirmation has the guard's row already."""
    from datetime import UTC, datetime

    from vector_trading.services.agent_events import MIN_TURN_SECONDS, AgentEvents

    waiting = session.work is not None and session.work["needs"] is not None
    if not failed and (waiting or seconds < MIN_TURN_SECONDS):
        return
    AgentEvents(env.settings.home, env.settings.db_path, lambda: datetime.now(UTC)).record(
        "failed" if failed else "finished", session.bot_id, session=session.id
    )


def _resolve_send_args(
    env: Env, new: bool, target: str | None, text: str | None
) -> tuple[bool, str | None, str]:
    from vector_trading.services.chat import ChatStore, get_db_path

    session_id: str | None = None
    if new:
        is_new, prompt_text = True, (text if text is not None else (target or ""))
    elif target in ("--new", "new"):
        is_new, prompt_text = True, (text if text is not None else "")
    elif text is not None:
        is_new, session_id, prompt_text = False, target, text
    elif target is not None:
        existing = ChatStore(get_db_path(env.settings.home)).get_session(target)
        if existing is not None:
            is_new, session_id, prompt_text = False, target, ""
        else:
            is_new, prompt_text = True, target
    else:
        is_new, prompt_text = True, ""

    if prompt_text == "-" or not prompt_text:
        stdin_val = env.stdin_text()
        if stdin_val:
            prompt_text = stdin_val.strip()
    if not prompt_text:
        raise ConfigError("Prompt text is required (pass text or '-' for stdin).")
    return is_new, session_id, prompt_text


def add(app: typer.Typer) -> None:
    app.add_typer(chat_app, name="chat")
    chat_app.add_typer(harnesses_app, name="harnesses")
    chat_app.add_typer(sessions_app, name="sessions")
    from vector_trading.cli.commands import chat_files

    chat_files.add(chat_app)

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
        name: Annotated[
            str, typer.Argument(help="Harness name, as `vth chat harnesses list` shows it.")
        ],
        path: Annotated[str | None, typer.Option("--path", "-p", help="Binary path.")] = None,
        model: Annotated[
            str | None, typer.Option("--model", "-m", help="Default model ID.")
        ] = None,
        effort: Annotated[
            str | None,
            typer.Option("--effort", help="Default effort of a new session (empty removes it)."),
        ] = None,
        enable: Annotated[
            bool | None,
            typer.Option("--enable/--disable", help="Enable or disable this harness."),
        ] = None,
        arg: Annotated[
            list[str] | None,
            typer.Option("--arg", "-a", help="Extra CLI flag (repeatable)."),
        ] = None,
        harness_home: Annotated[
            str | None,
            typer.Option(
                "--harness-home",
                help="Folder the harness is installed in or keeps its settings in "
                "(empty removes it). Also set by VT_<NAME>_HOME (the harness name in capitals).",
            ),
        ] = None,
        provider_name: Annotated[
            str | None,
            typer.Option(
                "--provider-name",
                help="Custom provider of the models NAME/<id>, such as ollama (empty removes "
                "the provider).",
            ),
        ] = None,
        provider_url: Annotated[
            str | None,
            typer.Option(
                "--provider-url",
                help="Base URL of the provider's OpenAI-compatible API, such as "
                "https://host/v1 (http only to this computer).",
            ),
        ] = None,
        provider_key_secret: Annotated[
            str | None,
            typer.Option(
                "--provider-key-secret",
                help="Secret-store name of the provider key: NAME (a secret of the father bot) "
                "or BOT/NAME; never the key itself (empty removes it).",
            ),
        ] = None,
    ) -> Result:
        """Configure binary path, model, enabled state or extra arguments for a harness.

        ``--path``, ``--harness-home``, ``--arg`` and the ``--provider-*`` options work only on a
        person's own terminal (:func:`common.local_program_setting`); the model and enable/disable
        work for every caller.
        """
        from vector_trading.cli.commands.common import local_program_setting
        from vector_trading.services.chat import get_config_path, update_harness_config

        fix = f"Run it on your terminal: vth chat harnesses set {name} --path PATH --arg FLAG"
        if path is not None:
            local_program_setting("chat harnesses set", "--path", "-p", [path], fix)
        if harness_home is not None:
            local_program_setting("chat harnesses set", "--harness-home", None, [harness_home], fix)
        if arg is not None:
            local_program_setting("chat harnesses set", "--arg", "-a", arg, fix)
        for option, value in (
            ("--provider-name", provider_name),
            ("--provider-url", provider_url),
            ("--provider-key-secret", provider_key_secret),
        ):
            if value is not None:
                local_program_setting("chat harnesses set", option, None, [value], fix)

        config_path = get_config_path(env.settings.home)
        if effort and effort.strip():
            from vector_trading.services.chat.harness_meta import check_effort

            check_effort(env.settings.home, name, effort.strip())
        if (provider_name, provider_url, provider_key_secret) != (None, None, None):
            from vector_trading.services.chat.provider import set_harness_provider

            set_harness_provider(
                config_path, name, provider_name, provider_url, provider_key_secret
            )
        info = update_harness_config(
            config_path,
            name=name,
            path=path,
            model=model,
            enabled=enable,
            extra_args=arg,
            home=harness_home,
            effort=effort,
        )
        record = render.record(list(info.to_dict().items()))
        return Result("vt.chat.harness_set.v1", info.to_dict(), record)

    # -- models --------------------------------------------------------------------------------

    @cmd(chat_app, "models", "vt.chat.models.v1", group="chat")
    def chat_models(
        env: Env,
        harness: Annotated[
            str, typer.Argument(help="Harness name, as `vth chat harnesses list` shows it.")
        ],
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
        from vector_trading.services.chat.harnesses import detect_harness, driver_at_home

        driver = driver_at_home(get_driver(harness), h_cfg)

        resolved_path, _ = detect_harness(driver, h_cfg)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{harness}' is not installed or detected. "
                f"Set path with: vth chat harnesses set {harness} --path <PATH>"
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
        harness: Annotated[
            str, typer.Argument(help="Harness name, as `vth chat harnesses list` shows it.")
        ],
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
        from vector_trading.services.chat.harnesses import detect_harness, driver_at_home

        driver = driver_at_home(get_driver(harness), h_cfg)

        resolved_path, _ = detect_harness(driver, h_cfg)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{harness}' is not installed or detected. "
                f"Set path with: vth chat harnesses set {harness} --path <PATH>"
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
        bot: Annotated[str | None, typer.Option("--bot", help="Filter by bot ID.")] = None,
    ) -> Result:
        """List stored chat sessions."""
        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        rows = [s.to_dict() for s in store.list_sessions(limit=limit, bot_id=bot)]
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
        data: dict[str, Any] = {"items": rows}
        if not os.environ.get("VT_BOT_ID"):  # an agent needs no suggestion what to ask
            from vector_trading.services.chat.suggestions import suggestions

            data["suggestions"] = suggestions(env.settings)
        return Result("vt.chat.sessions.list.v1", data, table)

    # -- sessions show -------------------------------------------------------------------------

    @cmd(sessions_app, "show", "vt.chat.sessions.show.v1", group="chat sessions")
    def sessions_show(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
    ) -> Result:
        """Show session details and message history."""
        import os

        from vector_trading.services.chat import ChatStore, get_db_path

        store = ChatStore(get_db_path(env.settings.home))
        session = store.get_session(session_id)
        if session is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")

        caller_bot = os.environ.get("VT_BOT_ID")
        if caller_bot and caller_bot != "father" and session.bot_id != caller_bot:
            from vector_trading.services.bots.authority import role_of
            from vector_trading.services.bots.errors import BotForbidden
            from vector_trading.services.bots.paths import bots_root

            members: tuple[str, ...] = ()
            if session.bot_id is not None:
                info = role_of(bots_root(env.settings.home), caller_bot)
                if info.role == "head":
                    members = info.members
            if session.bot_id is None or session.bot_id not in members:
                raise BotForbidden(
                    f"session '{session_id}' belongs to another bot",
                    reason="session",
                )
        from vector_trading.services.chat.attachments import session_attachments
        from vector_trading.services.chat.handover import senders
        from vector_trading.services.chat.items import session_items

        messages = store.get_messages(session_id)
        files = session_attachments(env.settings.home, store.db_path, session_id)
        sent = senders(store.db_path, session_id)
        msg_rows = [
            {**m.to_dict(), "attachments": files.get(m.id), "from_agent": sent.get(m.id)}
            for m in messages
        ]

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
            {
                "session": session.to_dict(),
                "messages": msg_rows,
                "items": session_items(store.db_path, session_id, home=env.settings.home),
            },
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
        bot: Annotated[str | None, typer.Option("--bot", help="Bot ID.")] = None,
    ) -> Result:
        """Create a new chat session."""
        from vector_trading.services.chat import (
            ChatStore,
            check_argv_value,
            get_config_path,
            get_db_path,
            load_config,
        )

        check_argv_value(model, "--model")
        check_argv_value(reasoning, "--reasoning")
        home = env.settings.home
        bot_obj = _load_bot_for_new(home, bot) if bot is not None else None
        cfg = load_config(get_config_path(home))
        h_name, _driver, _h_cfg, selected_model, selected_reasoning = _resolve_new_session_params(
            cfg, harness, model, reasoning, bot_obj
        )

        store = ChatStore(get_db_path(home))
        sess = store.create_session(
            harness=h_name,
            model=selected_model,
            title=title,
            reasoning=selected_reasoning,
            bot_id=bot,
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
        from vector_trading.services.chat.files import remove_session_folder

        remove_session_folder(env.settings.home, session_id)
        return Result(
            "vt.chat.sessions.delete.v1",
            {"id": session_id, "deleted": True},
            f"Deleted session {session_id}",
        )

    # -- sessions home / renew / harness -----------------------------------------------------

    @cmd(sessions_app, "home", "vt.chat.sessions.home.v1", group="chat sessions")
    def sessions_home(
        env: Env,
        bot: Annotated[str, typer.Option("--bot", help="Bot ID.")],
    ) -> Result:
        """Show the Home session of a bot; it is created on the first request and never deleted."""
        from vector_trading.services.chat import ChatStore, get_db_path

        bot_obj, defaults = _home_context(env.settings.home, bot)
        store = ChatStore(get_db_path(env.settings.home))
        sess, created = store.home_session(bot_obj.id, defaults, bot_obj.created_at)
        text = f"Home of bot {bot_obj.id}: {sess.id}" + (" (created)" if created else "")
        return Result(
            "vt.chat.sessions.home.v1", {"session": sess.to_dict(), "created": created}, text
        )

    @cmd(sessions_app, "renew", "vt.chat.sessions.renew.v1", group="chat sessions")
    def sessions_renew(
        env: Env,
        bot: Annotated[str, typer.Option("--bot", help="Bot ID.")],
        if_home: Annotated[
            str | None,
            typer.Option("--if-home", help="Renew only if this is the current Home session ID."),
        ] = None,
    ) -> Result:
        """End the Home session of a bot and start a new one; the old session is kept."""
        from vector_trading.services.chat import ChatStore, get_db_path

        bot_obj, defaults = _home_context(env.settings.home, bot)
        store = ChatStore(get_db_path(env.settings.home))
        new_home, previous = store.renew_home(bot_obj.id, defaults, if_home)
        text = f"Home of bot {bot_obj.id}: {new_home.id}" + (
            f" (previous {previous.id} kept)" if previous is not None else ""
        )
        return Result(
            "vt.chat.sessions.renew.v1",
            {
                "home": new_home.to_dict(),
                "previous": previous.to_dict() if previous is not None else None,
            },
            text,
        )

    @cmd(sessions_app, "harness", "vt.chat.sessions.harness.v1", group="chat sessions")
    def sessions_harness(
        env: Env,
        session_id: Annotated[str, typer.Argument(help="Session ID.")],
        harness: Annotated[
            str | None, typer.Option("--harness", "-h", help="Harness to use.")
        ] = None,
        model: Annotated[str | None, typer.Option("--model", "-m", help="Model ID.")] = None,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", "-r", help="Reasoning / effort level.")
        ] = None,
    ) -> Result:
        """Change the harness of a session; the new harness does not see earlier messages."""
        from vector_trading.services.chat import ChatStore, check_argv_value, get_db_path

        if harness is None:
            raise ConfigError("--harness is required.")
        check_argv_value(model, "--model")
        check_argv_value(reasoning, "--reasoning")
        home = env.settings.home
        store = ChatStore(get_db_path(home))
        existing = store.get_session(session_id)
        if existing is None:
            raise ConfigError(f"Chat session '{session_id}' not found.")
        sess, reset = _apply_harness(home, store, existing, harness, model, reasoning)
        text = f"Session {sess.id} uses {sess.harness} ({sess.model})" + (
            "; its conversation was reset" if reset else ""
        )
        return Result(
            "vt.chat.sessions.harness.v1",
            {"session": sess.to_dict(), "conversation_reset": reset},
            text,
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
        bot: Annotated[str | None, typer.Option("--bot", help="Bot ID.")] = None,
        schedule: Annotated[
            str | None,
            typer.Option("--schedule", help="Schedule ID that owns this turn."),
        ] = None,
        context_url: Annotated[
            str | None,
            typer.Option(
                "--context-url",
                help="Page route and query whose object is sent in front of the prompt as data.",
            ),
        ] = None,
        files: Annotated[
            list[str] | None,
            typer.Option(
                "--file",
                help="A file added with 'chat files add' to hand to the harness (repeat; only "
                "for a harness that takes files).",
            ),
        ] = None,
    ) -> Result:
        """Send a prompt to an agent harness and stream the response."""
        from datetime import UTC, datetime

        from vector_trading.errors import CancelledError
        from vector_trading.services.bots.authority import origin_of
        from vector_trading.services.bots.errors import ScheduleInvalid
        from vector_trading.services.bots.schedule_store import ScheduleStore
        from vector_trading.services.bots.triggers import local_text
        from vector_trading.services.chat import (
            ChatStore,
            SendRequest,
            Session,
            check_argv_value,
            get_config_path,
            get_db_path,
            get_driver,
            load_config,
            page_context,
            record_turn,
        )
        from vector_trading.services.chat.harness_home import driver_at_home
        from vector_trading.services.chat.records import TurnWork

        check_argv_value(model, "--model")
        check_argv_value(reasoning, "--reasoning")
        is_new, session_id, prompt_text = _resolve_send_args(env, new, target, text)
        home = env.settings.home
        if bot is not None:
            from vector_trading.services.bots.authority import require_target
            from vector_trading.services.bots.paths import bots_root

            require_target(bots_root(home), os.environ, "chat send", bot, "member")
        # Read before any session or message exists, so a bad URL stores nothing.
        page: page_context.PageContext | None = None
        if context_url is not None:
            page = page_context.resolve(env, context_url)
        store = ChatStore(get_db_path(home))
        cfg = load_config(get_config_path(home))

        existing: Session | None = None
        if not is_new and session_id is not None:
            existing = store.get_session(session_id)
            if existing is None:
                raise ConfigError(f"Chat session '{session_id}' not found.")
        # Checked before anything is stored, so a refused file leaves no message behind.
        from vector_trading.cli.commands.chat_files import chat_attachments

        attached = chat_attachments(home, existing, files, harness)

        schedule_obj: dict[str, Any] | None = None
        schedule_zone = "UTC"
        if schedule is not None:
            # A scheduled turn always opens a new session (Spec 32 section 9.2, D-129).
            if not is_new or bot is None:
                raise ScheduleInvalid("--schedule needs --new and --bot", reason="options")
            schedule_store = ScheduleStore(home, lambda: datetime.now(UTC))
            schedule_obj = schedule_store.get(bot, schedule)
            trigger = schedule_obj["trigger"]
            schedule_zone = (
                str(trigger["timezone"])
                if trigger["kind"] in ("once", "repeat", "cron")
                else str(schedule_store.settings()["default_timezone"])
            )

        if is_new or session_id is None:
            bot_obj = _load_bot_for_new(home, bot) if bot is not None else None
            h_name, driver, h_cfg, selected_model, selected_reasoning = _resolve_new_session_params(
                cfg, harness, model, reasoning, bot_obj
            )
            if schedule_obj is not None:
                stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                title = f"{schedule_obj['name']} · {local_text(stamp, schedule_zone)}"
            else:
                words = prompt_text.split()
                title = " ".join(words[:6]) if words else "New chat"
            sess = None  # stored below, once nothing but the harness is left to start
        else:
            if existing is None:
                raise ConfigError(f"Chat session '{session_id}' not found.")
            sess = existing
            bot_obj = _load_bot_for_session(home, sess, bot)
            sess, _reset = _apply_harness(home, store, sess, harness, model, reasoning)
            h_name = sess.harness
            h_cfg = cfg.harnesses.get(h_name)
            driver = driver_at_home(get_driver(h_name), h_cfg)
            selected_model = sess.model
            selected_reasoning = sess.reasoning

        from vector_trading.services.chat.harnesses import detect_harness

        resolved_path, _ = detect_harness(driver, h_cfg)
        if not resolved_path:
            raise ConfigError(
                f"Harness '{h_name}' is not installed or detected. "
                f"Set path with: vth chat harnesses set {h_name} --path <PATH>"
            )
        if h_cfg and not h_cfg.enabled:
            raise ConfigError(
                f"Harness '{h_name}' is disabled in configuration. "
                f"Enable it with: vth chat harnesses set {h_name} --enable"
            )

        from vector_trading.services.chat.provider import provider_endpoint

        provider = h_cfg.custom_provider if h_cfg is not None else None
        endpoint = (
            provider_endpoint(home, provider, selected_model, os.environ)
            if driver.accepts_provider
            else None
        )

        req_cwd: Path | None = None
        req_env: dict[str, str] | None = None
        notice: str | None = None
        extra_args = list(h_cfg.extra_args) if h_cfg else []
        shared_origin = env.shared.extra.get("origin") if env.shared is not None else None
        origin = str(shared_origin) if shared_origin is not None else origin_of(os.environ)
        if bot_obj is not None:
            from vector_trading.services.bots.instructions import materialize
            from vector_trading.services.bots.paths import bot_dir, bots_root

            root = bots_root(home)
            b_dir = bot_dir(root, bot_obj.id)
            notice = materialize(root, bot_obj.id, driver.instruction_file)
            req_cwd = b_dir
            req_env = {
                "VT_HOME": str(home.resolve()),
                "VT_BOT_ID": bot_obj.id,
                "VT_BOT_DIR": str(b_dir.resolve()),
                "VT_BOT_ORIGIN": origin,
            }
            extra_args = [*extra_args, *bot_obj.harness.extra_args]
        from vector_trading.services.chat.harnesses import harness_environment

        home_env = harness_environment(h_name, h_cfg)
        if home_env:
            req_env = {**home_env, **(req_env or {})}
        from vector_trading.services.chat.files import (
            attachment_note,
            pictures_folder,
            remove_session_folder,
        )

        # The block goes only into the harness prompt word and into context_json; the stored
        # message stays as typed (Spec 29 section 6.3).
        sent_prompt = prompt_text
        if page is not None:
            page = dataclasses.replace(page, sent_to=h_name)
            sent_prompt = f"{page_context.frame(page)}\n\n{prompt_text}"
        if attached:
            sent_prompt = f"{sent_prompt}\n\n{attachment_note(attached)}"
        sent_files = [f.to_dict() for f in attached]
        shown = {"attachments": sent_files} if attached else {}
        from vector_trading.services.chat import handover

        by_agent = bool(os.environ.get("VT_BOT_ID"))

        # Last, so a turn that ends before this leaves no empty session (Spec 32 section 8.7).
        opened = sess is None
        if sess is None:
            sess = store.create_session(
                harness=h_name,
                model=selected_model,
                title=title,
                reasoning=selected_reasoning,
                bot_id=bot,
                schedule_id=schedule,
            )
        try:
            pictures = str(pictures_folder(home, sess.id).resolve())
            asked = store.add_message(
                sess.id,
                role="user",
                content=prompt_text,
                context=page.to_record() if page is not None else None,
                files=sent_files,
                by_agent=by_agent,
                sender=handover.sent_from(store.db_path, os.environ, datetime.now(UTC)),
            )
        except BaseException:
            if opened:
                with contextlib.suppress(Exception):
                    store.delete_session(sess.id)
                    remove_session_folder(home, sess.id)
            raise
        req_env = {**(req_env or {}), "VT_CHAT_PICTURES_DIR": pictures}
        if bot_obj is not None:
            req_env["VT_CHAT_SESSION"] = sess.id  # the guard stores a refused command's need there

        # The schedule runner tells a scheduled turn, and an agent's own turn tells what it asked.
        tells = schedule is None and not by_agent
        started = time.monotonic()
        from vector_trading.services.chat.items import ITEM_EVENTS, Transcript

        chats = functools.partial(handover.questions_of, store.db_path, sess.id, asked.id)
        transcript = Transcript(home, lambda: datetime.now(UTC), opened=chats)
        # What a chat needs is cleared when the person writes in it, not when an agent does.
        with TurnWork(
            functools.partial(store.change_work, sess.id),
            asked.id,
            keep_needs=by_agent,
            rows=functools.partial(transcript.save_changed, store.db_path, asked.id),
        ) as work:
            working = store.get_session(sess.id)
            sess = dataclasses.replace(sess, work=working.work if working is not None else None)
            if page is None:
                env.event("start", session=sess.to_dict(), **shown)
            else:
                env.event("start", session=sess.to_dict(), context=page.to_event(), **shown)
            if notice is not None:
                env.notice(notice)

            req = SendRequest(
                prompt=sent_prompt,
                session_id=sess.id,
                model=selected_model,
                reasoning=selected_reasoning,
                conversation_id=sess.conversation_id,
                extra_args=extra_args,
                cancel_token=env.cancel,
                cwd=req_cwd,
                env=req_env,
                files=[f.path for f in attached],
                provider=endpoint,
                thread_usage=store.thread_usage(sess.id, sess.conversation_id),
            )
            from vector_trading.services.alpha_eval import turn as alpha_eval

            watch = alpha_eval.watch(
                env.settings,
                bot=bot_obj.id if bot_obj is not None else None,
                origin=origin,
                caller=os.environ.get("VT_BOT_ID"),
                schedule_id=schedule,
            )
            from vector_trading.services.chat.conversation import Conversation

            full_reply = ""
            conversation_id: str | None = sess.conversation_id
            usage: dict[str, Any] | None = None
            thread_usage: dict[str, Any] | None = None
            write_failed = False
            conversation = Conversation(store, sess, driver)
            try:
                for event in conversation.events(resolved_path, req):
                    work.saw(event)
                    ev_name = event.get("event")
                    if ev_name == "delta":
                        delta_str = event.get("text", "")
                        full_reply += delta_str
                        try:
                            env.event("delta", text=delta_str)
                        except Exception:
                            write_failed = True
                            raise
                    elif ev_name in ITEM_EVENTS:
                        if attached and event.get("output"):
                            # A tool's result may hold an attached file's bytes: never kept.
                            event = {**event, "output": ""}
                        item = transcript.add(event)
                        try:
                            if item is None:
                                pass
                            elif item["kind"] == "notice":
                                env.notice(item["text"])
                            else:
                                env.event(item["kind"], item=item)
                        except Exception:
                            write_failed = True
                            raise
                    elif ev_name == "result":
                        if event.get("model"):
                            selected_model = str(event["model"])
                        if event.get("conversation_id"):
                            conversation_id = str(event["conversation_id"])
                        if event.get("usage"):
                            usage = event["usage"]
                        thread_usage = event.get("thread_usage")
                        if event.get("response") and not full_reply:
                            full_reply = str(event["response"])
            except CancelledError:
                transcript.stop()
                transcript.save(store.db_path, asked.id)
                conversation.keep()
                raise
            except Exception as exc:
                transcript.save(store.db_path, asked.id)
                conversation.keep()
                # A delta vth could not write (a closed pipe) interrupts the turn; no failure.
                if not write_failed:
                    failure = _record_failure(home, h_name, resolved_path, exc)
                    # The reply of a turn that failed is stored, so a reload still shows it.
                    store.add_message(
                        sess.id,
                        role="assistant",
                        content=failure,
                        harness=h_name,
                        model=selected_model,
                    )
                    if tells:
                        _tell_turn(env, sess, True, 0.0)
                raise
            record_turn(home, h_name, True, None, None)
            transcript.save(store.db_path, asked.id)

            asst_msg = store.add_message(
                sess.id,
                role="assistant",
                content=full_reply,
                usage=usage,
                harness=h_name,
                model=selected_model,
                thread_usage=(conversation_id, thread_usage),
            )
        final_sess = store.update_session(
            sess.id,
            conversation_id=conversation_id,
            model=selected_model,
            reasoning=selected_reasoning,
        )
        if tells:
            _tell_turn(env, final_sess, False, time.monotonic() - started)

        evaluation = alpha_eval.finish(
            watch, session_id=sess.id, message_id=asst_msg.id, reap=env.shared is not None
        )
        result_data = {
            "session": final_sess.to_dict(),
            "message": asst_msg.to_dict(),
            "conversation_id": conversation_id,
            "usage": usage,
            "items": [{**item, "message_id": asked.id} for item in transcript.items],
            "evaluation": None if origin == "remote" else evaluation,
        }
        if page is not None:
            result_data["context"] = page.to_event()
        result_data.update(shown)
        return Result("vt.chat.send.v1", result_data, full_reply)

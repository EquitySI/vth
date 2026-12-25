"""Signing in before anything is kept (UX11-14): ``test``, ``add --verify`` and ``auth --resend``.

``connectors test CONNECTOR --fields-file -`` builds the connector in memory, signs in once with
the fields and keeps nothing: no account, no secret, no draft. ``connectors add --verify`` signs in
the same way on an account held in memory and saves it only once the venue accepted the
credentials, with the step the venue asks for next. ``connectors auth --resend`` asks the venue for
a new code where the pending step allows it (``connectors.auth.can_resend``), else
``RESEND_UNSUPPORTED``.

The fields reach this module from ``--fields-file`` (stdin or a 0600 file) or ``--field``, as for
``connectors add``; no message, log line or result carries a value. The only network call is the
venue's own sign-in, the call ``connectors auth`` makes.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, TypeVar

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import connectors as cc
from vector_trading.cli.runner import Env, Result, cmd

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector
    from vector_trading.connectors.models import AuthStep, Environment

__all__ = ["add", "resend", "verified_add"]

T = TypeVar("T")


def _cancellable(env: Env, work: Callable[[], Awaitable[T]]) -> T:
    """Run ``work``; the cancel token (Ctrl-C, ``VT_CANCEL_FILE``) stops it with nothing kept."""
    import asyncio

    from vector_trading.errors import CancelledError

    token = env.cancel

    async def main() -> T:
        task = asyncio.ensure_future(work())
        while True:
            done, _ = await asyncio.wait({task}, timeout=cc._CANCEL_POLL)
            if done:
                return task.result()
            if token.cancelled:
                task.cancel()
                try:
                    return await task
                except asyncio.CancelledError:
                    raise CancelledError("cancelled; nothing was kept.") from None

    return asyncio.run(main())


def _sign_in_once(
    env: Env,
    cls: type["Connector"],
    environment: "Environment",
    account: str,
    values: dict[str, str],
) -> "AuthStep | None":
    """Build the connector in memory and present ``values`` once; it is closed after.

    It gets the core's HTTP client, under the rule an account of it would have."""
    import contextlib

    from vector_trading.connectors import demo_guard
    from vector_trading.connectors.auth import try_sign_in
    from vector_trading.connectors.models import ConnectorConfig
    from vector_trading.connectors.service import ConnectorService, utc_now

    step = cls.auth_steps[0]
    declared = {spec.name for spec in cls.fields}
    asked = {spec.name for spec in step.fields}
    for name in sorted(values):
        if name not in declared | asked:
            raise cc._config_error(
                f"connector '{cls.id}' has no field '{name}'. "
                f"Fields: {', '.join(sorted(declared | asked))}.",
                name,
            )
    config = ConnectorConfig(
        connector_id=cls.id,
        account=account,
        environment=environment,
        fields={name: value for name, value in values.items() if name in declared},
    )
    base_url = demo_guard.class_base_url(cls, environment)
    rule = demo_guard.client_rule(cls.id, environment, cls, base_url)
    inputs = {name: value for name, value in values.items() if name in asked}

    async def work() -> "AuthStep | None":
        async with demo_guard.account_client(cls.id, rule, base_url) as client:
            connector = cls(config, http=client, clock=utc_now)
            try:
                # ``_venue`` keeps only the class of a non-connector error: its text may hold a
                # value.
                await ConnectorService._venue(connector.connect())
                return await ConnectorService._venue(try_sign_in(connector, inputs))
            finally:
                with contextlib.suppress(Exception):
                    await connector.close()

    return _cancellable(env, work)


def _step_line(step: Mapping[str, Any] | None) -> str:
    if step is None:
        return ""
    return f"The venue asks for '{step['id']}' next.\n" + cc._step_text(step)


def add(app: typer.Typer) -> None:
    @cmd(app, "test", "vt.connectors.test.v1", group="connectors")
    def connectors_test(
        env: Env,
        connector_id: Annotated[str, typer.Argument(help="The connector id.")],
        account: Annotated[
            str, typer.Option("--account", help="The name the venue sees; nothing is saved.")
        ] = "test",
        environment: Annotated[
            str | None,
            typer.Option("--env", help="sandbox or live; optional, as for 'connectors add'."),
        ] = None,
        field: cc.FieldOpt = None,
        fields_file: cc.FieldsFile = None,
        fields_env_file: cc.FieldsEnvFile = None,
    ) -> Result:
        """Sign in once with the given fields and keep nothing: no account, no secret, no draft."""
        from vector_trading.connectors.registry import default_environment

        from_file = cc._file_fields(env, fields_file)
        from_file.update(
            cc._env_file_fields(env, fields_env_file, connector_id, environment, fields_file)
        )
        chosen = (
            default_environment(connector_id)
            if environment is None
            else cc._environment(environment)
        )
        cls = cc._connector_class(connector_id, chosen)
        values = cc._inputs(env, cls, field, from_file)
        from_env = cc._overrides().get(connector_id, {})
        merged = {**from_env, **values}
        present = {name for name, value in merged.items() if value}
        merged.update(
            cc._complete(env, cls.auth_steps[0].fields, present, what=f"connector '{connector_id}'")
        )
        step = _sign_in_once(env, cls, chosen, account, merged)
        shown = None if step is None else step.to_dict()
        data = {
            "connector": connector_id,
            "environment": chosen.value,
            "account": account,
            "accepted": True,
            "authenticated": step is None,
            "step": shown,
            "kept": False,
        }

        def text() -> str:
            head = f"{connector_id}: the venue accepted the credentials. Nothing was kept."
            return render.join(head, _step_line(shown))

        return Result("vt.connectors.test.v1", data, text)


def verified_add(
    env: Env,
    target: str,
    environment: "Environment",
    fields: dict[str, str],
    caps_currency: str | None,
) -> Result:
    """``connectors add --verify``: sign in on an account held in memory, then save it.

    The account is checked and signed in through a ``ConnectorService`` over a ``MemoryStore``, so
    a refused sign-in leaves no file. Once the venue accepted the credentials, the document (with
    its sign-in, or the step that waits for a code) goes to the home's store.
    """
    from vector_trading.connectors.credentials import MemoryStore
    from vector_trading.connectors.service import AccountRef, ConnectorService

    ref = AccountRef.parse(target)
    home = Path(env.settings.home)
    service = cc._service(env)

    def taken() -> None:
        if service.store.load(ref.connector, ref.account) is not None:
            raise cc._config_error(
                f"account '{ref.key}' already exists. Remove it first or pick another name.",
                "account",
            )

    taken()
    trial = ConnectorService(home, store=MemoryStore(), overrides=cc._overrides(), actor=env.actor)

    async def work() -> dict[str, Any]:
        async with trial:
            trial.add_account(
                ref.key, environment=environment, fields=fields, caps_currency=caps_currency
            )
            return await trial.auth(ref.key)

    signed = _cancellable(env, work)
    document = trial.store.load(ref.connector, ref.account)
    assert document is not None  # noqa: S101 - add_account stored it
    taken()
    service.store.save(document)
    result = cc._change("add", ref.key, account=service.get_account(ref.key))
    result.data["step"] = signed["step"]
    plain = result.text

    def text() -> str:
        shown = plain() if callable(plain) else plain or ""
        return render.join(shown, _step_line(signed["step"]))

    result.text = text
    return result


def resend(
    env: Env,
    key: str,
    cls: type["Connector"],
    view: Mapping[str, Any],
    inputs: Mapping[str, str],
) -> dict[str, Any]:
    """``connectors auth KEY --resend``: the pending step of ``view``, submitted without a code."""
    from vector_trading.connectors.auth import can_resend, resend_inputs

    step = cc._step_to_complete(cls, view)
    if (step is None or not can_resend(step)) and any(can_resend(s) for s in cls.auth_steps):
        raise cc._config_error(
            f"no code is waiting for '{key}'. Run 'vth connectors auth {key}' first.", "resend"
        )
    return cc._auth(env, key, resend_inputs(step or cls.auth_steps[0], inputs))

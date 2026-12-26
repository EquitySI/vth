"""``serve``, ``ui`` and ``tui``: start a client (Spec 28 §4.2, Spec 30 §5)."""

import os
import shutil
import socket
import subprocess
import threading
import unicodedata
import webbrowser
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError
from vector_trading.product import LEGACY_TUI_PROG, TUI_PROG
from vector_trading.version import __version__

if TYPE_CHECKING:
    from vector_trading.services.remote.store import PairCode


#: Seconds an idle connection stays open, on every address. uvicorn's default of 5 s closes it
#: just as a person taps again, and the phone app then sends on a closing connection.
IDLE_SECONDS = 75

LAPTOP_HINT = (
    "for a laptop, start vth serve --remote and pair its browser with: "
    "vth remote pair --scope operator"
)


def _local(host: str, allow_remote: bool) -> None:
    if host in ("127.0.0.1", "localhost", "::1"):
        return
    if not allow_remote:
        raise ConfigError(
            f"'{host}' is not a local address. The server runs your alpha code without a login; "
            f"pass --allow-remote only on a network you trust ({LAPTOP_HINT})."
        )
    typer.echo(
        f"warning: --allow-remote serves every command with no login; {LAPTOP_HINT}", err=True
    )


def _check_port(port: int) -> None:
    if not 1 <= port <= 65535:
        raise ConfigError("--port must be between 1 and 65535")


def _env_host() -> str | None:
    """``VT_HOST``: the address to bind when ``--host`` is not given; empty counts as unset."""
    value = os.environ.get("VT_HOST", "").strip()
    return value or None


def _env_port() -> int | None:
    """``VT_PORT``: the port when ``--port`` is not given; empty counts as unset."""
    value = os.environ.get("VT_PORT", "").strip()
    if not value:
        return None
    if not value.isascii() or not value.isdigit():
        raise ConfigError("VT_PORT must be a whole number between 1 and 65535")
    return int(value)


def _end_dead_runs(env: Env) -> None:
    """Mark interrupted every run whose process died, before the server opens the store (Spec 12
    section 5.1)."""
    from vector_trading.services.store_recover import interrupt_dead_runs

    interrupt_dead_runs(env.settings.db_path)


def _uvicorn(host: str, port: int, **options: Any) -> None:
    """Run the app with uvicorn. uvicorn exits the process when the server cannot start; that
    becomes a ``ConfigError``, so ``--json`` still prints one error envelope (Spec 13 section 8)."""
    import uvicorn

    try:
        uvicorn.run(
            "vector_trading.server.app:create_app",
            host=host,
            port=port,
            factory=True,
            timeout_keep_alive=IDLE_SECONDS,
            **options,
        )
    except SystemExit as exc:
        if exc.code in (None, 0):
            raise
        raise ConfigError(
            f"the server could not start on {host}:{port}; the log above gives the cause, such as "
            "a port already in use. Stop the program on that port or pass another --port."
        ) from None


def _run_server(env: Env, host: str, port: int, reload: bool) -> None:
    if env.settings.home:
        os.environ["VT_HOME"] = str(env.settings.home)
    _end_dead_runs(env)
    _uvicorn(host, port, reload=reload, proxy_headers=False)


def _export_line(scheme: str, host: str, port: int) -> str:
    """The banner lines of the live export stream and the MCP endpoint (Spec 38 section 8.1)."""
    shown = f"[{host}]" if ":" in host else host
    base = f"{scheme}://{shown}:{port}/api/v1/export"
    return (
        f"  live export: {base}/events (create a key: vth export keys create NAME)\n"
        f"  MCP: {base}/mcp (header Authorization: Bearer <key>)"
    )


def _allow_lists(allow_host: list[str], allow_origin: list[str]) -> tuple[list[str], list[str]]:
    """Merge the options with ``VT_ALLOWED_HOSTS`` and ``VT_ALLOWED_ORIGINS``, check every entry
    and write the merged, sorted lists back for the app factory (Spec 26 section 4.7)."""
    from vector_trading.services.origins import parse_host_list, parse_origin_list

    hosts = parse_host_list(os.environ.get("VT_ALLOWED_HOSTS", ""))
    origins = parse_origin_list(os.environ.get("VT_ALLOWED_ORIGINS", ""))
    for item in allow_host:
        hosts |= parse_host_list(item)
    for item in allow_origin:
        origins |= parse_origin_list(item)
    merged_hosts = sorted(hosts)
    merged_origins = sorted(origins)
    os.environ["VT_ALLOWED_HOSTS"] = ",".join(merged_hosts)
    os.environ["VT_ALLOWED_ORIGINS"] = ",".join(merged_origins)
    return merged_hosts, merged_origins


NODE_LINE = (
    "  worker     runs backtest, optimize and data download for its paired main; pair it "
    "with: vth nodes pair-code"
)
COMMANDS_LINE = (
    "  commands   ACCEPTED: its paired main may run any program of this machine as this user "
    "(started with --accept-commands)"
)


def _check_node_home(env: Env, pair: bool) -> None:
    """A worker's home holds no credential, and pairs with a main, not a phone."""
    from vector_trading.services.remote.nodes import credential_reasons

    if pair:
        raise ConfigError("--pair makes a phone's code; at a worker run: vth nodes pair-code")
    reasons = credential_reasons(env.settings.home, dict(os.environ))
    if reasons:
        raise ConfigError(f"{'; '.join(reasons)}: serve the worker from another home")


TLS_NETWORK_LINE = (
    "TLS with a self-signed certificate: traffic is encrypted; "
    "the phone app trusts only the fingerprint below"
)


def _access_line(hosts: list[str], origins: list[str]) -> str:
    names = ", ".join(["localhost", "any IP address", *hosts])
    pages = ", ".join(["same origin", "Vite dev", *origins])
    return f"  answers to: {names}; web pages: {pages}; cross-site reads of /api/ refused"


def _format_banner(
    name: str,
    advertised_host: str,
    port: int,
    active_devices_count: int,
    candidates: list[tuple[str, str]],
    pair_code: "PairCode | None" = None,
    *,
    scheme: str = "http",
    fingerprint: str | None = None,
) -> str:
    from vector_trading.services.remote import pairing
    from vector_trading.services.remote.address import BANNER_NETWORK_LINES, classify
    from vector_trading.services.remote.link import build_short_link

    host_disp = f"[{advertised_host}]" if ":" in advertised_host else advertised_host
    url = f"{scheme}://{host_disp}:{port}"
    net_cls = classify(advertised_host)
    if scheme == "https" and fingerprint is not None:
        net_line = TLS_NETWORK_LINE
    else:
        net_line = BANNER_NETWORK_LINES.get(net_cls, "traffic is NOT encrypted")

    addr_parts: list[str] = []
    for c_ip, c_cls in candidates:
        if c_ip == advertised_host:
            addr_parts.append(f"{c_ip} {c_cls} (chosen)")
        else:
            addr_parts.append(f"{c_ip} {c_cls}")
    addr_line = ", ".join(addr_parts)

    lines = [
        f'Vector Trading Harness remote server "{name}" on {url}',
        f"  network    {net_line}",
        f"  devices    {active_devices_count} paired (list them with: vth remote devices)",
        (
            "  phone      watch runs, datasets, paper trading, connectors, alerts, activity and "
            "usage, mark alerts and activity read, control paper trading, chat, set up and "
            "delete agents, add schedules, update the PC; nothing else"
        ),
        f"  addresses  {addr_line}",
    ]
    if fingerprint is not None:
        lines.append(f"  fingerprint {fingerprint}")

    if pair_code is not None:
        code_disp = pairing.format_code(pair_code.code)
        lines.append(f"pair a phone: code {code_disp}, expires {pair_code.expires} (in 5 min)")
        lines.append(f"  {build_short_link(scheme, advertised_host, port)}")

    return "\n".join(lines)


def add(app: typer.Typer) -> None:
    @cmd(app, "serve", "vt.serve.v1", gateway=False)
    def serve(
        env: Env,
        host: Annotated[
            str | None,
            typer.Option(
                help="Address to bind (default $VT_HOST, else 127.0.0.1 without --remote; "
                "auto with --remote)."
            ),
        ] = None,
        port: Annotated[
            int | None,
            typer.Option(
                help="Port (default $VT_PORT, else 8000 without --remote; 8765 with --remote)."
            ),
        ] = None,
        allow_remote: Annotated[bool, typer.Option(help="Allow a non-local address.")] = False,
        allow_host: Annotated[
            list[str] | None,
            typer.Option(
                "--allow-host",
                help="Also answer to this host name (repeatable; without --remote).",
            ),
        ] = None,
        allow_origin: Annotated[
            list[str] | None,
            typer.Option(
                "--allow-origin",
                help="Also take requests from pages on this http(s) origin "
                "(repeatable; without --remote).",
            ),
        ] = None,
        reload: Annotated[bool, typer.Option(help="Reload on code changes (development).")] = False,
        remote: Annotated[
            bool, typer.Option("--remote", help="Start in remote companion mode.")
        ] = False,
        name: Annotated[
            str | None, typer.Option(help="Server name shown on phone (with --remote).")
        ] = None,
        allow_public: Annotated[
            bool, typer.Option(help="Allow binding public and any addresses.")
        ] = False,
        pair: Annotated[
            bool, typer.Option(help="Create pairing code at startup (with --remote).")
        ] = False,
        tls: Annotated[
            bool,
            typer.Option(
                "--tls",
                help="Serve HTTPS with a self-signed certificate (with --remote).",
            ),
        ] = False,
        no_scheduler: Annotated[
            bool,
            typer.Option(
                "--no-scheduler",
                help="Do not start the scheduler loop that fires due schedules; the spool "
                "replay, the worker check and the sign-in check still run.",
            ),
        ] = False,
        node: Annotated[
            bool,
            typer.Option(
                "--node",
                help="Serve as a compute worker of a paired main (remote mode, no scheduler).",
            ),
        ] = False,
        accept_commands: Annotated[
            bool,
            typer.Option(
                "--accept-commands",
                help="With --node: also run the registered bot commands the paired main sends, "
                "as this user. Off by default.",
            ),
        ] = False,
    ) -> Result:
        """Start the gateway and the web UI (one process)."""
        import ipaddress

        from vector_trading.services.dispatch.readiness import COMMANDS_ENV
        from vector_trading.services.remote import remote_dir
        from vector_trading.services.remote.address import auto_select_address, classify
        from vector_trading.services.remote.server_json import (
            is_server_live,
            read_server_json,
            remove_server_json,
            write_server_json,
        )
        from vector_trading.services.remote.store import PairCode, RemoteStore

        if accept_commands and not node:
            raise ConfigError("--accept-commands is only allowed with --node")
        os.environ.pop(COMMANDS_ENV, None)  # only the flag turns it on, never the environment
        if accept_commands:
            os.environ[COMMANDS_ENV] = "1"
        if node:
            _check_node_home(env, pair)
            remote = no_scheduler = True
            os.environ["VT_NODE"] = "1"
        else:
            os.environ.pop("VT_NODE", None)
        # The app factory starts the scheduler from this variable (Spec 32 section 8.2); the
        # explicit flag wins over an inherited value. Either value starts the server's checks.
        os.environ["VT_SCHEDULER"] = "0" if no_scheduler else "1"

        if not remote:
            if host == "auto":
                raise ConfigError("--host auto is only allowed with --remote")
            if name is not None:
                raise ConfigError("--name is only allowed with --remote")
            if allow_public:
                raise ConfigError("--allow-public is only allowed with --remote")
            if pair:
                raise ConfigError("--pair is only allowed with --remote")
            if tls:
                raise ConfigError("--tls is only allowed with --remote")
            hosts, origins = _allow_lists(allow_host or [], allow_origin or [])

            final_host = host if host is not None else (_env_host() or "127.0.0.1")
            env_port = _env_port() if port is None else None
            final_port = port if port is not None else (env_port if env_port is not None else 8000)
            _check_port(final_port)
            _local(final_host, allow_remote)
            typer.echo(
                f"Vector Trading Harness on http://{final_host}:{final_port} "
                "(gateway: /api/v1/cli, docs: /docs)",
                err=True,
            )
            typer.echo(_access_line(hosts, origins), err=True)
            typer.echo(_export_line("http", final_host, final_port), err=True)
            _run_server(env, final_host, final_port, reload)
            return Result("vt.serve.v1", {"host": final_host, "port": final_port}, "")

        # --remote mode (Spec 30 §5.1)
        if allow_host or allow_origin:
            raise ConfigError("--allow-host and --allow-origin are only allowed without --remote")
        if allow_remote:
            raise ConfigError("use --allow-public with --remote")
        if reload:
            raise ConfigError("--reload is not allowed with --remote")

        final_port = port if port is not None else 8765
        _check_port(final_port)

        if name is None:
            server_name = socket.gethostname()[:64]
        else:
            if len(name) < 1 or len(name) > 64:
                raise ConfigError("--name must be between 1 and 64 characters")
            if any(unicodedata.category(c).startswith("C") for c in name):
                raise ConfigError("--name must not contain control characters")
            server_name = name

        is_auto = host is None or host == "auto"
        if not is_auto and host is not None:
            host_clean = host.strip()
            try:
                ipaddress.ip_address(host_clean)
            except ValueError:
                raise ConfigError(
                    f"'{host_clean}' is not a valid IP literal. "
                    "With --remote pass an IP literal or 'auto'; host names are refused."
                ) from None
            cls = classify(host_clean)
            if cls == "invalid":
                raise ConfigError(f"refusing to bind {host_clean}: invalid address")
            if cls in ("public", "any") and not allow_public:
                label = "all interfaces" if cls == "any" else "public address"
                raise ConfigError(
                    f"refusing to bind {host_clean} ({label}) without --allow-public. "
                    "Use a VPN or LAN address, or pass --allow-public if you mean it."
                )
        else:
            cls = "auto"
            host_clean = "auto"

        # Step 2: Check server.json
        server_info = read_server_json(env.settings.home)
        if server_info is not None and is_server_live(server_info, home=env.settings.home):
            existing_host = server_info.get("host")
            existing_port = server_info.get("port")
            existing_scheme = server_info.get("scheme", "http")
            h_str = f"[{existing_host}]" if ":" in str(existing_host) else str(existing_host)
            raise ConfigError(
                f"a remote server already runs for this home at {existing_scheme}://{h_str}:{existing_port}"
            )

        # Step 3: Choose advertised address
        if is_auto:
            chosen_ip, candidates = auto_select_address()
            bind_host = chosen_ip
            advertised_host = chosen_ip
        elif cls == "any":
            chosen_ip, candidates = auto_select_address()
            bind_host = host_clean
            advertised_host = chosen_ip
        else:
            bind_host = host_clean
            advertised_host = host_clean
            _chosen, candidates = auto_select_address()
            if not any(c[0] == advertised_host for c in candidates):
                candidates.insert(0, (advertised_host, cls))

        # Step 3b: TLS certificate for every advertised address (Spec 30 §5.9)
        from vector_trading.services.remote.tls import TlsCertificate, ensure_tls

        tls_cert: TlsCertificate | None = None
        if tls:
            san_addresses = [advertised_host, *(candidate[0] for candidate in candidates)]
            tls_cert = ensure_tls(env.settings.home, san_addresses)

        # Step 4: Write server.json and set env vars
        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        server_data = {
            "pid": os.getpid(),
            "host": advertised_host,
            "port": final_port,
            "bind": bind_host,
            "name": server_name,
            "started": now_iso,
            "scheme": "https" if tls_cert is not None else "http",
            "version": __version__,
        }
        if tls_cert is not None:
            server_data["fp"] = tls_cert.fingerprint
        write_server_json(env.settings.home, server_data)

        os.environ["VT_REMOTE"] = "1"
        os.environ["VT_REMOTE_NAME"] = server_name
        os.environ["VT_REMOTE_HOST"] = advertised_host
        os.environ["VT_REMOTE_PORT"] = str(final_port)
        if env.settings.home:
            os.environ["VT_HOME"] = str(env.settings.home)

        # Step 5: Check device count and create code if needed
        r_dir = remote_dir(env.settings.home)
        store = RemoteStore(r_dir / "remote.sqlite3")
        active_devs = [d for d in store.devices() if d.revoked == 0]
        pair_code: PairCode | None = None
        if not node and (pair or not active_devs):
            pair_code = store.create_code(ttl_seconds=300, label=None)

        # Step 6: Print banner
        banner_text = _format_banner(
            name=server_name,
            advertised_host=advertised_host,
            port=final_port,
            active_devices_count=len(active_devs),
            candidates=candidates,
            pair_code=pair_code,
            scheme="https" if tls_cert is not None else "http",
            fingerprint=tls_cert.fingerprint if tls_cert is not None else None,
        )
        typer.echo(banner_text, err=True)
        if node:
            typer.echo(NODE_LINE, err=True)
            if accept_commands:
                typer.echo(COMMANDS_LINE, err=True)
        scheme = "https" if tls_cert is not None else "http"
        typer.echo(_export_line(scheme, advertised_host, final_port), err=True)
        if not node:
            typer.echo(
                "  laptop: open the address above in a browser and type a code from: "
                "vth remote pair --scope operator",
                err=True,
            )

        # Step 7: Run uvicorn
        try:
            _end_dead_runs(env)
            _uvicorn(
                bind_host,
                final_port,
                reload=False,
                proxy_headers=False,
                server_header=False,
                ssl_certfile=str(tls_cert.cert_path) if tls_cert is not None else None,
                ssl_keyfile=str(tls_cert.key_path) if tls_cert is not None else None,
            )
        finally:
            remove_server_json(env.settings.home)

        return Result("vt.serve.v1", {"host": bind_host, "port": final_port}, "")

    @cmd(app, "ui", "vt.ui.v1", gateway=False)
    def ui(
        env: Env,
        port: Annotated[int, typer.Option(help="Port.")] = 8000,
        no_open: Annotated[
            bool, typer.Option("--no-open", help="Do not open the browser.")
        ] = False,
    ) -> Result:
        """Start the gateway and open the web UI in the browser."""
        _check_port(port)
        url = f"http://127.0.0.1:{port}"
        if not no_open:
            threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        typer.echo(f"Vector Trading Harness on {url}", err=True)
        _run_server(env, "127.0.0.1", port, False)
        return Result("vt.ui.v1", {"url": url}, "")

    @cmd(app, "tui", "vt.tui.v1", gateway=False)
    def tui(
        env: Env,
        binary: Annotated[str | None, typer.Option(help="Path of the vth-tui executable.")] = None,
    ) -> Result:
        """Start the terminal UI (the separate vth-tui program)."""
        if binary is not None:  # only on a person's own terminal (common.local_program_setting)
            from vector_trading.cli.commands.common import local_program_setting

            fix = "Run it on your terminal: vth tui --binary PATH"
            local_program_setting("tui", "--binary", None, [binary], fix)
        found = binary or shutil.which(TUI_PROG) or shutil.which(LEGACY_TUI_PROG)
        if not found:
            raise ConfigError(
                "the terminal UI is not installed. Build it with: "
                "cargo install --path apps/tui, or pass --binary PATH."
            )
        code = subprocess.call([found, "--home", str(env.settings.home)])  # noqa: S603
        return Result("vt.tui.v1", {"exit_code": code}, "")

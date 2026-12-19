"""``remote`` commands: manage pairing, devices and status (Spec 30 §5.6, Spec 28)."""

import socket
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

runner.ERROR_CODES["CodesTooOften"] = ("PAIR_RATE_LIMITED", runner.EXIT_USER)

remote_app = typer.Typer(help="Manage remote companion devices and pairing.", no_args_is_help=True)

__all__ = ["add"]

#: The scopes ``remote pair`` makes codes for; ``worker`` codes come from ``vth nodes pair-code``.
PAIR_SCOPES = ("mobile", "operator")


def _item(device: Any, refused_at: str | None, idle: str | None) -> dict[str, Any]:
    """One row of ``remote devices``; ``refused_at``: a revoked device dialed in and was refused."""
    return {
        "id": device.id,
        "name": device.name,
        "platform": device.platform,
        "scope": device.scope,
        "label": device.label,
        "created": device.created,
        "last_seen": device.last_seen,
        "last_ip": device.last_ip,
        "revoked": bool(device.revoked == 1),
        "revoked_at": device.revoked_at,
        "refused_at": refused_at,
        "idle_expires": idle,
    }


def add(app: typer.Typer) -> None:
    app.add_typer(remote_app, name="remote")

    # -- pair -------------------------------------------------------------------------------------

    @cmd(remote_app, "pair", "vt.remote.pair.v2", group="remote", gateway=True)
    def pair_cmd(
        env: Env,
        ttl: Annotated[int, typer.Option(help="TTL in seconds (60..900).")] = 300,
        label: Annotated[str | None, typer.Option(help="Label for device (max 64 chars).")] = None,
        host: Annotated[
            str | None, typer.Option(help="Advertised host if server not running.")
        ] = None,
        port: Annotated[
            int | None, typer.Option(help="Advertised port if server not running.")
        ] = None,
        scope: Annotated[
            str,
            typer.Option(help="mobile: a phone (the default); operator: a laptop's browser."),
        ] = "mobile",
    ) -> Result:
        """Create a pairing code and show the link a phone or a laptop opens."""
        from vector_trading.services.remote import pairing, remote_dir, store_v3
        from vector_trading.services.remote.address import classify
        from vector_trading.services.remote.link import build_link, build_short_link
        from vector_trading.services.remote.server_json import is_server_live, read_server_json
        from vector_trading.services.remote.store import RemoteStore, check_code_ttl

        check_code_ttl(ttl)
        if scope not in PAIR_SCOPES:
            raise ConfigError("--scope must be mobile or operator")
        if label is not None and len(label) > 64:
            raise ConfigError("--label must be at most 64 characters")

        server_info = read_server_json(env.settings.home)
        server_running = False
        name: str
        adv_host: str
        adv_port: int
        scheme = "http"
        fp: str | None = None

        if server_info is not None and is_server_live(server_info, home=env.settings.home):
            server_running = True
            adv_host = str(server_info["host"])
            adv_port = int(server_info["port"])
            name = str(server_info.get("name") or socket.gethostname()[:64])
            scheme = str(server_info.get("scheme", "http"))
            raw_fp = server_info.get("fp")
            if scheme == "https":
                if (
                    not isinstance(raw_fp, str)
                    or len(raw_fp) != 64
                    or any(char not in "0123456789abcdef" for char in raw_fp)
                ):
                    raise ConfigError(
                        "the remote server did not publish a certificate fingerprint; "
                        "restart it with: vth serve --remote --tls"
                    )
                fp = raw_fp
        else:
            if host is not None and port is not None:
                adv_host = host
                adv_port = port
                name = socket.gethostname()[:64]
                server_running = False
            else:
                raise ConfigError(
                    "no remote server is running for this home; start one with: "
                    "vth serve --remote (or pass --host and --port)"
                )

        # Build both links first: a bad address must not end the code on show.
        try:
            link = build_short_link(scheme, adv_host, adv_port)
            if scope == "operator":  # a laptop opens the web UI, which asks for the code
                link = link.removesuffix("/pair") + "/"
            app_link = build_link(adv_host, adv_port, name, fp=fp)
        except ValueError as exc:
            raise ConfigError(str(exc)) from None

        r_dir = remote_dir(env.settings.home)
        store = RemoteStore(r_dir / "remote.sqlite3")
        wait = store_v3.code_retry_after(store)
        if wait:
            raise store_v3.CodesTooOften(wait)
        code_rec = store.create_code(ttl_seconds=ttl, label=label, scope=scope)
        code_display = pairing.format_code(code_rec.code)

        data = {
            "code": code_display,
            "link": link,
            "app_link": app_link,
            "host": adv_host,
            "port": adv_port,
            "scheme": scheme,
            "fp": fp,
            "name": name,
            "network": classify(adv_host),
            "created": code_rec.created,
            "expires": code_rec.expires,
            "ttl_seconds": ttl,
            "label": label,
            "server_running": server_running,
            "replaced": code_rec.replaced,
        }

        rec_text = render.record(
            [
                ("Link", link),
                ("Code", code_display),
                ("Expires", f"{code_rec.expires} (in {ttl // 60} min)"),
                ("Server", f"{name} ({link.removesuffix('/pair').removesuffix('/')})"),
            ]
        )
        where = (
            "On the laptop: open the link in a browser and type the code."
            if scope == "operator"
            else 'On the phone: open the link, or open the app and tap "Pair with a PC".'
            " Then type the code."
        )
        body_parts = [rec_text, where]
        if not server_running:
            body_parts.insert(0, render.warning("no remote server is running for this home yet"))
        text_out = "\n\n".join(body_parts)

        return Result("vt.remote.pair.v2", data, text_out)

    # -- devices ----------------------------------------------------------------------------------

    @cmd(remote_app, "devices", "vt.remote.devices.v1", group="remote", gateway=True)
    def devices_cmd(env: Env) -> Result:
        """List all paired devices, newest first."""
        from vector_trading.services.remote import remote_dir, store_v3
        from vector_trading.services.remote.store import RemoteStore, idle_expires

        r_dir = remote_dir(env.settings.home)
        store = RemoteStore(r_dir / "remote.sqlite3")
        dev_list = store.devices()
        refused = store_v3.refused_times(store)

        items = [_item(d, refused.get(d.id), idle_expires(d)) for d in dev_list]

        if not dev_list:
            text_out = "No paired devices. Pair one with: vth remote pair"
        else:
            rows = [
                {
                    "id": d.id,
                    "name": d.name,
                    "platform": d.platform,
                    "label": d.label or "-",
                    "created": d.created,
                    "last_seen": d.last_seen,
                    "last_ip": d.last_ip,
                    "state": "revoked" if d.revoked == 1 else "active",
                }
                for d in dev_list
            ]
            text_out = render.table(
                rows,
                [
                    ("id", "ID", "l"),
                    ("name", "Name", "l"),
                    ("platform", "Platform", "l"),
                    ("label", "Label", "l"),
                    ("created", "Created", "l"),
                    ("last_seen", "Last seen", "l"),
                    ("last_ip", "Last address", "l"),
                    ("state", "State", "l"),
                ],
            )

        return Result("vt.remote.devices.v1", {"items": items}, text_out)

    # -- rename -----------------------------------------------------------------------------------

    @cmd(remote_app, "rename", "vt.remote.rename.v1", group="remote", gateway=True)
    def rename_cmd(
        env: Env,
        device_id: Annotated[str, typer.Argument(help="Device ID to rename.")],
        name: Annotated[str, typer.Option(help="The new name: 1 to 64 characters.")],
    ) -> Result:
        """Give a paired device a new name; answers the changed device row."""
        from vector_trading.services.remote import remote_dir, store_v3
        from vector_trading.services.remote.store import RemoteStore, idle_expires

        store = RemoteStore(remote_dir(env.settings.home) / "remote.sqlite3")
        renamed = store_v3.rename_device(store, device_id, name)
        device = next(d for d in store.devices() if d.id == device_id)
        refused = store_v3.refused_times(store).get(device_id)
        text = f"Renamed {device_id}: {renamed['was']} -> {renamed['name']}."
        return Result("vt.remote.rename.v1", _item(device, refused, idle_expires(device)), text)

    # -- revoke -----------------------------------------------------------------------------------

    @cmd(remote_app, "revoke", "vt.remote.revoke.v1", group="remote", gateway=True)
    def revoke_cmd(
        env: Env,
        device_id: Annotated[str | None, typer.Argument(help="Device ID to revoke.")] = None,
        all: Annotated[bool, typer.Option("--all", help="Revoke all active devices.")] = False,
    ) -> Result:
        """Revoke a paired device by ID or all active devices."""
        from vector_trading.services.remote import remote_dir
        from vector_trading.services.remote.store import RemoteStore

        if (device_id is None and not all) or (device_id is not None and all):
            raise ConfigError("pass a device id or --all")

        r_dir = remote_dir(env.settings.home)
        store = RemoteStore(r_dir / "remote.sqlite3")

        if all:
            revoked_devs = store.revoke_all()
            revoked_ids = [d.id for d in revoked_devs]
            data = {"revoked": revoked_ids, "already_revoked": []}
            if not revoked_ids:
                text = "No active devices."
            elif len(revoked_ids) == 1:
                text = f"Revoked {revoked_ids[0]} ({revoked_devs[0].name})."
            else:
                text = f"Revoked {len(revoked_ids)} devices."
            return Result("vt.remote.revoke.v1", data, text)

        if device_id is None:
            raise ConfigError("pass a device id or --all")
        target_id = device_id
        # Check if already revoked
        with store._lock, store._connect() as conn:
            cur = conn.execute("SELECT name, revoked FROM devices WHERE id = ?", (target_id,))
            row = cur.fetchone()
            if row is None:
                raise ConfigError(f"device '{target_id}' not found")
            dev_name = str(row["name"])
            was_revoked = int(row["revoked"]) == 1

        if was_revoked:
            data = {"revoked": [], "already_revoked": [target_id]}
            text = f"{target_id} was already revoked."
        else:
            store.revoke(target_id)
            data = {"revoked": [target_id], "already_revoked": []}
            text = f"Revoked {target_id} ({dev_name})."

        return Result("vt.remote.revoke.v1", data, text)

    # -- status -----------------------------------------------------------------------------------

    @cmd(remote_app, "status", "vt.remote.status.v1", group="remote", gateway=True)
    def status_cmd(env: Env) -> Result:
        """Show status of the remote server and paired devices."""
        from vector_trading.services.remote import remote_dir
        from vector_trading.services.remote.address import classify
        from vector_trading.services.remote.server_json import is_server_live, read_server_json
        from vector_trading.services.remote.store import RemoteStore

        server_info = read_server_json(env.settings.home)
        is_live = server_info is not None and is_server_live(server_info, home=env.settings.home)

        server_dict: dict[str, Any] | None = None
        if is_live and server_info is not None:
            host_val = str(server_info["host"])
            port_val = int(server_info["port"])
            scheme_val = str(server_info.get("scheme", "http"))
            host_disp = f"[{host_val}]" if ":" in host_val else host_val
            url = f"{scheme_val}://{host_disp}:{port_val}"
            net = classify(host_val)
            fp_val = server_info.get("fp")
            server_dict = {
                "pid": int(server_info["pid"]),
                "host": host_val,
                "port": port_val,
                "bind": str(server_info["bind"]),
                "name": str(server_info["name"]),
                "started": str(server_info["started"]),
                "url": url,
                "network": net,
            }
            if isinstance(fp_val, str):
                server_dict["fp"] = fp_val

        r_dir = remote_dir(env.settings.home)
        store = RemoteStore(r_dir / "remote.sqlite3")
        all_devs = store.devices()
        active_cnt = sum(1 for d in all_devs if d.revoked == 0)
        revoked_cnt = sum(1 for d in all_devs if d.revoked == 1)
        pending_cnt = store.pending_codes()

        data = {
            "running": is_live,
            "server": server_dict,
            "devices": {
                "active": active_cnt,
                "revoked": revoked_cnt,
            },
            "pending_codes": pending_cnt,
        }

        rec_pairs = [
            ("Server", "running" if is_live else "not running"),
            ("Name", server_dict["name"] if server_dict else "-"),
            ("URL", server_dict["url"] if server_dict else "-"),
            ("Network", server_dict["network"] if server_dict else "-"),
            (
                "Fingerprint",
                str(server_dict.get("fp")) if server_dict and server_dict.get("fp") else "-",
            ),
            ("Started", server_dict["started"] if server_dict else "-"),
            ("PID", str(server_dict["pid"]) if server_dict else "-"),
            ("Devices", f"{active_cnt} active, {revoked_cnt} revoked"),
            ("Pending codes", str(pending_cnt)),
        ]
        text_out = render.record(rec_pairs)

        return Result("vt.remote.status.v1", data, text_out)

# Run the site in Docker

One command builds the image and starts the web site. Everything the server keeps lives in one
folder of your computer, `~/.vth`, which is mounted into the container as its home.

```bash
make docker-up          # creates ~/.vth, builds the image, starts the site, prints how to open it
# open http://localhost:8976
make docker-down        # stops it; ~/.vth stays
```

`make docker-up` also uses the Traefik route (below) when the Docker network `traefik-network` exists on the
computer; `VT_COMPOSE_FILES="compose.yaml"` (or any list of files) overrides that choice.

Without `make`: `mkdir -p ~/.vth && docker compose up -d --build`.

## Variables

| Variable | Default | What it does |
|---|---|---|
| `VT_HOME_DIR` | `~/.vth` | The folder on the host that is the home of the server (`VT_HOME=/vth` inside). |
| `VT_HOST` | `0.0.0.0` | The address the port is published on. Use `127.0.0.1` to keep the site on this computer. |
| `VT_PORT` | `8976` | The port of the site, inside the container and on the host. |
| `VT_TRAEFIK_HOST` | `vector-trading.equitysi.local` | The host name of the Traefik route (below). |
| `VT_UID`, `VT_GID` | `1000` | The user the container runs as; set them to `id -u` and `id -g` when yours differ, so the files in `~/.vth` are yours. |

`vth serve` itself reads `VT_HOST` and `VT_PORT` when `--host` and `--port` are not given. A bare `vth serve`
keeps its local defaults (`127.0.0.1:8000`) because the server has no login; the image and the compose file
pass `--allow-remote` and the `0.0.0.0:8976` defaults. Anything that can reach the port can run alpha code:
publish it only on a network you trust ([server access](server_access.md)).

## What is in `~/.vth`

```
~/.vth/
  alphas/      your alpha files (the sample alphas are copied here once, into an empty folder)
  data/        datasets (parquet), the database
  profiles/    profiles
  chat/        harnesses.json (harness settings), chat.sqlite3, harness status
  bots/        bot profile folders
  connectors/  encrypted connector credentials
```

Configuration and updates come from here, so a rebuilt image keeps them. Back the folder up as it is.

## Harness homes

The harnesses (`claude`, `codex`, `agy`, ...) run on the computer that runs `vth`. When a harness is installed
somewhere vth does not look, give it a home folder; vth then looks for the program inside it
(`bin/`, `local/`, `.local/bin/`, `node_modules/.bin/`) and, for `claude` and `codex`, passes the folder to
the harness as `CLAUDE_CONFIG_DIR` / `CODEX_HOME`:

```bash
vth chat harnesses set claude --harness-home /opt/tools/claude      # on your own terminal; kept in ~/.vth/chat/harnesses.json
VT_CODEX_HOME=/opt/tools/codex vth chat harnesses            # the variable wins over the file
```

The variable is `VT_<NAME>_HOME` (`VT_CLAUDE_HOME`, `VT_CODEX_HOME`, `VT_AGY_HOME`, ...). A configured `--path`
still wins, and a program found on `PATH` is used as before.

The image holds no harness. To use one from the container, mount its folder and set the variable, for example
`-v /opt/tools/claude:/harness/claude` with `VT_CLAUDE_HOME=/harness/claude` in a `compose.override.yaml`.
Keep credentials in the mounted folders: never write one into an image.

## Behind Traefik

```bash
make docker-up          # adds compose.traefik.yaml by itself when traefik-network exists
docker compose -p vector-trading -f compose.yaml -f compose.traefik.yaml up -d      # the same, by hand
```

The route is `Host(`vector-trading.equitysi.local`)` on the `web` entrypoint, to port `VT_PORT`, on the external
network `traefik-network`. Set `VT_TRAEFIK_HOST` for another name. The server has no login: use this only behind
authentication or on a trusted network.

**The name must be mapped on the computer of the browser.** A `.local` name has no DNS entry, so the browser
cannot find it until the computer that runs the browser knows the address of the Traefik host. Add one line to
`/etc/hosts` (Windows: `C:\Windows\System32\drivers\etc\hosts`), with the address of the computer that runs
Traefik; `make docker-up` prints the line:

```
192.168.1.107 vector-trading.equitysi.local
```

Check the route without a browser: `curl -H 'Host: vector-trading.equitysi.local' http://<traefik host>/healthz`.
If that answers but the browser does not, the hosts line is missing on the browser's computer.

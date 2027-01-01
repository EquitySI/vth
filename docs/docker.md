# Run the site in Docker

One command builds the image and starts the web site. Everything the server keeps lives in one
folder of your computer, `~/.vth`, which is mounted into the container as its home.

```bash
make docker-up          # creates ~/.vth, builds the image, starts the site, prints how to open it
# open http://localhost:8976
make docker-down        # stops it; ~/.vth stays
```

`make docker-up` also uses the Traefik route (below) when the Docker network `traefik-network` exists on the
computer, and `compose.override.yaml` (last) when that file is next to `compose.yaml`; it prints the
`docker compose` command it runs. `VT_COMPOSE_FILES="compose.yaml"` (or any list of files) replaces that
choice, the override file included: name it in the list to keep it.

Without `make`: `mkdir -p ~/.vth && docker compose up -d --build`.

## Variables

| Variable | Default | What it does |
|---|---|---|
| `VT_HOME_DIR` | `~/.vth` | The folder on the host that is the home of the server (`VT_HOME=/vth` inside). |
| `VT_HOST` | `0.0.0.0` | The address the port is published on. Use `127.0.0.1` to keep the site on this computer. |
| `VT_PORT` | `8976` | The port of the site, inside the container and on the host. |
| `VT_TRAEFIK_HOST` | `vth.equitysi.local` | The host name of the Traefik route (below). |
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
  EXAMPLES.md  what the first start built for you to read (below)
  examples.log what each step of it did
```

Configuration and updates come from here, so a rebuilt image keeps them. Back the folder up as it is.

## The example

The first start fills the home with a worked example, so you can open the site and read alphas, runs, an
optimization and bots. It is simulated and generated offline: it is **not market data**.

- the dataset `example_sim` (8 symbols, daily bars 2021 to 2024, from the `factor-sim` market of the `synthetic` source);
- the alphas `demo_momentum`, `demo_reversion`, `demo_trend` and `demo_blend` in `alphas/`;
- a backtest of each, a comparison of `demo_trend` with its risk controls, an optimization of `demo_momentum`
  with a train and test split and a walk-forward optimization of `demo_reversion` (the Runs page);
- the department `research` with the bots `demo-researcher`, `demo-backtester` and `demo-risk`, made from the shipped templates;
- `EXAMPLES.md` in the home: what was created and the commands to read it.

The first start runs `vth examples generate`, the command the site and the desktop app run too. It takes about
half a minute and runs once (the marker `~/.vth/.examples-seeded`); an alpha file you already have stays as it
is, and a failed step is written to `~/.vth/examples.log` and does not stop the server. It starts no bot and
uses no network. When it ends it records one alert, which a paired phone can read.

```bash
docker exec vth vth examples status           # was it made, and how many steps failed
docker exec vth vth examples generate --force # run it again (the same inputs reuse the stored runs)
VT_EXAMPLES=0 docker compose up -d            # no example at all (add it to compose.override.yaml to keep it off)
```

## Live sessions

A live session on a demo account ([docs/cli/15_live_session.md](cli/15_live_session.md)) is a process inside the
container. When the container stops, its sessions stop with it. When it starts again, `vth serve` brings back each
session that you did not stop: it settles the orders without an answer first, and sends no order a second time.
Set `VT_CONNECTORS_KEY`, if you use it, for the container and not only in a `docker exec`: a session that comes back
gets its variables from the server.

## Plugins in the image

`scripts/bundled_plugins.json` names the plugins the image includes, one row for each: its `id`, its
`version` and the `commit` the plugin catalog lists for that version. The list may be empty. It has the nine
chat harnesses of the group `chat` too, so a chat in the container needs no install, only the
[program of the harness](#harness-clis-in-the-container), which the image does not have.

```json
[{"id": "<owner>/<name>", "version": "1.0.0", "commit": "<40 hex digits>"}]
```

`docker build` installs each package at its commit, with the checks of `vth plugins install`. A commit the
catalog does not list stops the build, and so does a `equitysi/dnse-sandbox` that cannot place an order on
the made-up DNSE its package carries. The build reads the catalog and the repository of the plugins; the
running container sends nothing for them. `vth plugins list` shows them as `included`.

A market profile is copied into `~/.vth/profiles` at the first start of a new home. A home that was used
before, and a profile you made yourself, stay as they are.

A plugin you install inside a running container is gone with the container: add a row and build the image
again to keep it.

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

The image holds the plugins of the harnesses and no program of one. To use one from the container, mount its folder and set the variable, for example
`-v /opt/tools/claude:/harness/claude` with `VT_CLAUDE_HOME=/harness/claude` in a `compose.override.yaml`.
Keep credentials in the mounted folders: never write one into an image.

## Your own model endpoint

`opencode` can answer from your own OpenAI-compatible endpoint (Ollama on this computer, or behind an
HTTPS proxy that asks for a bearer key). The key goes in the secret store, never in a file or a command
line; the harness gets it in its environment for that turn only:

```bash
vth bots secrets set father OLLAMA_API_KEY                  # paste the key at the hidden prompt
vth chat harnesses set opencode --provider-name ollama \
  --provider-url https://llm.example/v1 --provider-key-secret OLLAMA_API_KEY   # on your own terminal
vth chat send --new --harness opencode --model ollama/qwen2.5:0.5b "Reply with exactly PONG"
```

A model the harness does not offer is an error (`MODEL_NOT_OFFERED`), never an answer from another model.
`http://` is taken only for `localhost`, `127.0.0.1` and `::1` ([Spec 29](../specs/29_CHAT_HARNESSES.md)
section 2.4).

## Harness CLIs in the container

To run the CLIs installed on the host (`claude`, `agy`, `codex`) inside the container, opt in to
`compose.harness.example.yaml`. It is not used unless you name it:

```bash
cp compose.harness.example.yaml compose.harness.yaml
# delete the mounts of the CLIs you do not use from the copy, set the variables of the others
# in .env (next to compose.yaml) or in the shell, then:
VT_COMPOSE_FILES="compose.yaml compose.traefik.yaml compose.harness.yaml" make docker-up
VT_COMPOSE_FILES="compose.yaml compose.harness.yaml" make docker-up        # without Traefik
```

Use the same `VT_COMPOSE_FILES` for `make docker-down`. `make` does not read `.env`: put
`VT_COMPOSE_FILES` in the shell. Every path comes from a variable, and an unset one stops
`docker compose` with its name (`required variable VT_HARNESS_AGY_BIN is missing a value`). A mount that is not
in your copy needs no variable: with codex alone, keep the mounts of `/opt/codex` and `/usr/bin/bwrap`, delete
the other four and set only `VT_HARNESS_CODEX_DIR`.

| Variable | On the host | In the container | Mode |
|---|---|---|---|
| `VT_HARNESS_CLAUDE_BIN` | the `claude` program (one file) | `/usr/local/bin/claude` | read-only |
| `VT_HARNESS_AGY_BIN` | the `agy` program (one file) | `/usr/local/bin/agy` | read-only |
| `VT_HARNESS_CODEX_DIR` | the whole release folder of `codex` (the one that holds `bin/codex`) | `/opt/codex`, and its `codex-resources/bwrap` also at `/usr/bin/bwrap` | read-only |
| `VT_HARNESS_CLAUDE_DIR` | the state folder of `claude` (its `~/.claude`) | `/tmp/.claude` | read-write |
| `VT_HARNESS_GEMINI_DIR` | the state folder of `agy` (its `~/.gemini`) | `/tmp/.gemini` | read-write |
| `VT_HARNESS_CODEX_STATE_DIR` | a new folder for the sign-in and settings of `codex`; its mount is a comment until you want it ([below](#sign-in-to-codex)) | `/tmp/.codex` | read-write |

- **Programs are read-only**: nothing in the container can replace them. `claude` and `agy` are single files on
  `PATH`: point each variable at the real, self-contained executable (for `claude`, the file in
  `~/.local/share/claude/versions/`), not at a launcher script or a symlink that needs other files. `codex`
  needs the files beside it, such as the `bwrap` program of its sandbox, so its whole release folder is
  mounted; its plugin looks for the program at `/opt/codex/bin/codex` by itself. When the host updates a CLI to a new path, change the variable and run
  `make docker-up` again.
- **State folders are read-write** because the CLIs write their settings, sessions and refreshed logins there.
  `HOME` is `/tmp` in the container and it runs as `VT_UID:VT_GID`, so they land in `/tmp/.claude` and
  `/tmp/.gemini`, and the host folders must belong to that user.
- **Logins.** A CLI keeps its login in its state folder or in the keyring of the host. The container has no
  keyring, so a CLI may need a one-time login inside the container: `docker exec -it vth claude`, then
  `/login`; for codex see [below](#sign-in-to-codex). A login kept in a mounted folder survives a rebuild; one
  written elsewhere in `/tmp` does not.

### OpenCode in the container

The `vth` image does not contain the `opencode` program, and `compose.harness.example.yaml` has no mount for it.
It is one self-contained file (its installer puts it at `~/.opencode/bin/opencode`): add a read-only mount of it
to your `compose.harness.yaml`, under `volumes:` of `services: app:`, at a place that is on the `PATH`:

```yaml
      - type: bind
        source: /home/me/.opencode/bin/opencode   # the real file on the host, not a link to it
        target: /usr/local/bin/opencode
        read_only: true
```

After `make docker-up`, `docker exec vth opencode --version` prints its version and `vth chat harnesses` lists it.
Your own model endpoint is set on your own terminal, as [above](#your-own-model-endpoint). opencode writes its
state below `/tmp` in the container (`HOME` is `/tmp`), so its sessions and sign-ins go when the container is made
again.

### Sign in to Codex

`codex` is not on the `PATH` of the container, so call it by its path:

```bash
docker exec -it vth /opt/codex/bin/codex login --device-auth   # prints an address and a code for your browser
docker exec vth /opt/codex/bin/codex login status
```

Without `--device-auth` the browser has to reach a port inside the container, which is not published. With an API
key use `login --with-api-key`, which reads the key from its standard input (`docker exec -i`, without `-t`):
feed it from a variable such as `OPENAI_API_KEY`, never as text in the command. Codex warns that its home is
under `/tmp`; that stops neither the sign-in nor the sandbox.

**Keep the sign-in.** It is written to `/tmp/.codex`, with codex's `config.toml`. That folder is part of the
container, so both are lost when the container is made again: `make docker-down`, or `make docker-up` after
a new image or a changed compose file. To keep them, make a new folder that belongs to `VT_UID`
(`mkdir -m 700 <folder>`), set `VT_HARNESS_CODEX_STATE_DIR` to it, uncomment the mount of `/tmp/.codex` in your
copy, run `make docker-up` and sign in once more. The price: the sign-in then lies in a folder of the host, and
everything in the container can read and change it. Do not name your own `~/.codex`: the container could then
change the settings and the sign-in of the codex you use on the host.

### Codex in the container

Codex runs each command of its agent in its own sandbox. That sandbox needs a user namespace, and Docker's
default seccomp and AppArmor profiles forbid one. So in this container codex answers, but **every command it
tries fails**. vth does not choose for you; these are the two ways, and neither is on by default:

1. **Lift the profiles** of the container, in your own `compose.harness.yaml` under `services: app:`

   ```yaml
   security_opt: ["seccomp=unconfined", "apparmor=unconfined"]
   ```

   Codex's sandbox then works: its commands read files, and write only where codex's `sandbox_mode` lets them.
   Both entries are needed. On Ubuntu with `kernel.apparmor_restrict_unprivileged_userns = 1` (tried on 26.04)
   it also needs codex's `bwrap` at `/usr/bin/bwrap`, the path that Ubuntu's AppArmor profile names: the
   example mounts it there, so keep that mount. Without it the sandbox ends with
   `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted`. The price: the two profiles are gone for
   everything in the container (vth, its bots, its plugins and every other harness), not for codex alone.

   Try it without a model or a sign-in: `docker exec vth /opt/codex/bin/codex sandbox -- cat /etc/hostname`
   prints the name of the container.
2. **Turn codex's own sandbox off** with `sandbox_mode = "danger-full-access"` in codex's `config.toml`
   (`/tmp/.codex/config.toml` in the container) and rely on the container. The file is lost with the container
   unless you [keep that folder](#sign-in-to-codex). Docker's profiles stay as they are. The price: a command of
   codex can do what vth can: read and change `/vth` and the mounted state folders, and use the network.

Codex can also leave a command out of what it reports, so a turn that shows no tool call may still have run
one ([Spec 29](../specs/29_CHAT_HARNESSES.md) section 6.2).

**Security.** vth has no login. Anything that can run a command in the container (a bot, a plugin, an alpha,
anyone who reaches the site) can run these CLIs with their logins and read or change their state folders. Use
it only where you would let those run as you. Never mount the Docker socket, a whole home folder, SSH keys,
cloud credentials or a keyring, and never write a secret into the compose file or `.env`.

## Behind Traefik

```bash
make docker-up          # adds compose.traefik.yaml by itself when traefik-network exists
docker compose -p vector-trading -f compose.yaml -f compose.traefik.yaml up -d      # the same, by hand
```

The route is `Host(`vth.equitysi.local`)` on the `web` entrypoint, to port `VT_PORT`, on the external
network `traefik-network`. Set `VT_TRAEFIK_HOST` for another name. The server has no login: use this only behind
authentication or on a trusted network.

**The name must be mapped on the computer of the browser.** A `.local` name has no DNS entry, so the browser
cannot find it until the computer that runs the browser knows the address of the Traefik host. Add one line to
`/etc/hosts` (Windows: `C:\Windows\System32\drivers\etc\hosts`), with the address of the computer that runs
Traefik; `make docker-up` prints the line:

```
192.168.1.107 vth.equitysi.local
```

Check the route without a browser: `curl -H 'Host: vth.equitysi.local' http://<traefik host>/healthz`.
If that answers but the browser does not, the hosts line is missing on the browser's computer.

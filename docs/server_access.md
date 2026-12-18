# Server access: host names, other sites and reads

`vth serve` and `vth ui` start a server that runs your alpha code and has no login. It binds
`127.0.0.1` unless you pass `--host` (or set `VT_HOST`) with `--allow-remote`. The Docker install binds
`0.0.0.0:8976`: see [Run the site in Docker](docker.md). On top of that, a guard in front of
every route refuses requests that a web page could send on your behalf: a host name the server was
not given, a page from another site, and, in local mode, a cross-site read of `/api/`. This page
says what passes, how to allow a name or an origin, what changes behind a proxy, and what the guard
cannot stop. The rules themselves are in
[Spec 26 section 4.7](../specs/26_PYTHON_API_AND_VITE_UI.md).

The guard stops web pages, not programs. Anything that can open a connection to the port, such as
a local program, a bot's agent or, with `--allow-remote`, a device on your network, can still call
the server.

## Who can reach the server

Each request goes through three checks, in this order. The first one that refuses answers.

| Check | Local mode (`vth serve`, `vth ui`) | Remote mode (`vth serve --remote`) |
|---|---|---|
| `Host` | exactly one valid `Host`; the name is any IP address, `localhost` or a listed name; the port is not compared | exactly one valid `Host`; any name |
| `Origin` | none, the server's own origin, `http://localhost:5173`, `http://127.0.0.1:5173` or a listed origin | none, or the server's own origin |
| Reads | a `GET` or `HEAD` under `/api/` must show it is not cross-site (see [Reads of `/api/`](#reads-of-api)) | no read rule; every route except `GET /healthz`, `GET /pair` and pairing needs a device token |

A valid host name holds only ASCII letters, digits, `-`, `_` and `.`. Case and a trailing dot do not
matter. An IPv6 address goes in brackets, `[::1]:8000`, with no zone ID (`%`).

So, in local mode, with no option:

* the web UI and `/docs` on `http://127.0.0.1:8000`, `http://localhost:8000` or `http://[::1]:8000`
  work;
* a LAN or VPN address, `0.0.0.0` and a published Docker port work, because every IP address is
  allowed;
* a host name other than `localhost`, such as `mypc.local`, gets 400 until you list it;
* a page on another site cannot write, because its `POST` carries its `Origin`, which gets 403;
* a page on another site cannot make the server read either: its `GET` under `/api/` gets 403
  (except in the [gaps](#what-the-guard-cannot-stop));
* a link from another site still opens the web UI, because pages outside `/api/` only serve files.

## Allow a host name or an origin

Local mode only:

| Option of `vth serve` (repeatable) | Variable (comma list) | An entry is |
|---|---|---|
| `--allow-host NAME` | `VT_ALLOWED_HOSTS` | an exact host name: no wildcard, no leading dot, no port, no scheme |
| `--allow-origin URL` | `VT_ALLOWED_ORIGINS` | an exact `http://host[:port]` or `https://host[:port]`: no path, never `null` |

```bash
vth serve --host 0.0.0.0 --allow-remote --allow-host mypc.local
VT_ALLOWED_HOSTS=mypc.local,vt.example.lan vth serve --host 0.0.0.0 --allow-remote
vth serve --allow-origin https://dash.example.lan
```

* `serve` merges the options with the variables, checks every entry and stops before it binds if
  one is bad, naming it. Bad hosts: `*.lan`, `.lan`, `mypc:8000`, `http://mypc`, `a;b`. Bad
  origins: `null`, `mypc.lan`, `http://mypc.lan/ui`.
  An IP address or `localhost` in the host list is accepted and changes nothing.
* After its first line, `serve` prints what it allows, for example:
  `  answers to: localhost, any IP address, mypc.local; web pages: same origin, Vite dev; cross-site reads of /api/ refused`.
* `vth ui` has no options for this; it reads the two variables. A bad value stops the server with
  a `ConfigError` when it starts.
* A listed origin is also added to the server's CORS list.
* `--remote` refuses both options ("--allow-host and --allow-origin are only allowed without
  --remote"), and remote mode reads neither variable.

List only names that you control and that point at this machine. Whoever controls a name's DNS can
point it at your machine from a page of theirs (DNS rebinding), and the server would answer that
page as its own.

The refusal tells you what to run. A name that is not listed gets 400 `HOST_NOT_ALLOWED`:

```text
this server does not answer to the host name 'mypc.local'; to use it, start it with: vth serve --allow-host mypc.local
```

A page on an origin that is not listed gets 403 `ORIGIN_NOT_ALLOWED`:

```text
this server takes no requests from pages on https://dash.example.lan; to allow it, start it with: vth serve --allow-origin https://dash.example.lan
```

## LAN, containers and proxies

* **LAN by IP address** (`vth serve --host 0.0.0.0 --allow-remote`): works with no option. Reads of
  `/api/` from scripts need `X-Requested-By` (next section).
* **LAN by name**: add `--allow-host NAME`.
* **Container** (`compose.yaml`): the server is published on `127.0.0.1:8000` only, which works as
  it is. The default file joins no external network and has no Traefik route.
* **Container behind Traefik** (`compose.traefik.yaml`): the server has no login, so use this file
  only behind authentication or on a trusted network. Set `VT_TRAEFIK_HOST` to the host name
  Traefik serves, such as `vth.example.test`, and start both files:

  ```bash
  VT_TRAEFIK_HOST=vth.example.test docker compose -f compose.yaml -f compose.traefik.yaml up -d
  ```

  The override joins the external `traefik-network`, routes `Host(...)` of that name to the server
  on the `web` entrypoint, and lists the same name in `VT_ALLOWED_HOSTS`. Without the variable,
  compose refuses to start. A test checks that the rule and the variable match.
* **Vite dev** (`cd web && npm run dev`): open `http://localhost:5173`. Its proxy sends the target,
  `127.0.0.1:8000`, as `Host`, and the dev page's `POST`s pass because the two dev origins are
  always allowed. Keep `npm run dev` on `localhost`. Do not open it on a LAN address
  (`npm run dev -- --host`): see the gaps below.

### Keep the client's `Host` at the proxy

A proxy in front of the server must pass on the `Host` header the browser sent, unchanged. Traefik
does so by default. Check your proxy's setting: some replace `Host` with the address of the server
they forward to.

The guard trusts `Host` to name what the browser asked for. A proxy that replaces it with an
allowed value, such as `127.0.0.1:8000`, hides that name from the server, and the server never
reads `X-Forwarded-Host` or `Forwarded`. Then:

* **Over plain HTTP, the guard cannot stop DNS rebinding through the proxy**, even if the proxy
  listens on loopback only, unless the proxy checks `Host` itself. A page that rebinds its own name
  to the proxy is same-origin there. It can send `X-Requested-By`, so its reads of `/api/` pass and
  it can read the answers. Its `POST`s carry its own `Origin`, which is refused unless you listed
  it.
* **When the new `Host` is a loopback IP address** and browsers reach the proxy without Fetch
  Metadata (a plain-HTTP LAN address or name), a page on any other site also passes the read rule
  through the proxy: the server sees a loopback `Host` and no `Sec-Fetch-Site`, which is what curl
  on loopback looks like.
* **Every page's `POST` is refused**, your own included, because the page's `Origin` no longer
  matches `Host`. To let it through, list the public origin with `--allow-origin`. That fixes the
  `POST`s and nothing else.

## Reads of `/api/`

Some `GET` routes under `/api/` act when they are called: the connector routes call the venue,
some with your stored key, and a key the venue refuses makes the server rewrite the stored account
file; the update check calls GitHub; the symbol and quote routes call a data vendor. A page needs
no `Origin` to send a `GET`, so in local mode a `GET` or `HEAD` under `/api/` (and a websocket
handshake there) passes only when one of these holds:

1. it has an `Origin`, which the Origin check already allowed;
2. it has an `X-Requested-By` header with any non-empty value;
3. it has exactly one `Sec-Fetch-Site`, and the value is `same-origin`, as the browser sends from
   the server's own pages;
4. it has no `Sec-Fetch-Site`, and its `Host` is a loopback IP address: `127.0.0.0/8` or `[::1]`.

Otherwise the answer is 403 `CROSS_SITE_REQUEST`. A server under a root path (`uvicorn --root-path`
or a mount) applies the rule to its own `/api/` paths. Pages outside `/api/` (`/healthz`, `/docs`,
`/redoc`, `/openapi.json`, `/assets` and the web UI) only serve, so the read rule does not apply
to them; the `Host` and `Origin` checks do.

What this means in practice:

* **The web UI** is not affected: it calls the server with same-origin `POST`s only.
* **curl and scripts on `127.0.0.1` or `[::1]`** work as before.
* **curl and scripts through `localhost`, a LAN address, `0.0.0.0` or a name** get 403 with this
  message until they add the header:

  ```text
  a read of /api/ needs the header X-Requested-By (any value), or a call to 127.0.0.1 or [::1]
  ```

  ```bash
  curl -H 'X-Requested-By: curl' http://localhost:8000/api/v1/runs
  ```

  `localhost` is not trusted here because whether a browser sends it Fetch Metadata depends on the
  browser.
* **A `GET` URL typed in the address bar**, bookmarked or opened from another app gets 403, with
  this message (and on a plain-HTTP LAN address or name, the `X-Requested-By` one above):

  ```text
  this server takes no reads of /api/ from other sites or from the address bar; use the web UI or /docs on this server
  ```

  Use the web UI, `/docs` or curl.
* **`/docs` "Try it out" over a plain-HTTP LAN address or name** gets 403 on `GET` routes, because
  browsers send no Fetch Metadata to such an address. Its `POST`s and the web UI work. On loopback or
  over HTTPS it works.
* On a read under `/api/` in local mode with neither an allowed `Origin` nor a non-empty
  `X-Requested-By`, a `Sec-Fetch-Site` value other than `cross-site`, `same-site`, `same-origin` or
  `none`, or more than one such header, gets 403: "the Sec-Fetch-Site header is not one valid value".

## Remote mode

`vth serve --remote` is for the phone app, a laptop's browser and the desktop app
([distributed mode](distributed_mode.md)). The device token is the boundary, so the server does not
check host names (phones pair by name) and has no read rule. It still refuses a missing, repeated or
malformed `Host` with 400, and any `Origin` other than its own with 403: "remote mode takes no
requests from pages of other sites, only from its own web UI". It serves the web UI only to a
laptop paired with `vth remote pair --scope operator`, which keeps its token in an `HttpOnly`,
`SameSite=Strict` cookie; a call of `/api/` on that cookie also needs the header `X-Requested-By`. Every refusal, except one of `GET /healthz`, writes a line to
`<home>/remote/audit.log` with the kind as `code` and the reason.

A phone pairs with a short link and a typed code. `vth remote pair` shows both, for example
`http://100.101.102.103:8765/pair` and `ABCD-EFGH`. The link opens a page that holds no code: the
server's name, its address and an "Open the app" button. The code works once, for at most 15 minutes,
and a new code ends the one before. A phone that is not used for 90 days is revoked.

## What a refusal looks like

The body is the server's usual error body. `details.reason` says why, and one more field shows the
header as received (`""` when it was missing, the values joined with `", "` when it was repeated,
cut to 255 characters).

| Status | `kind` | Reasons | Field |
|---|---|---|---|
| 400 | `HOST_NOT_ALLOWED` | `host_missing`, `host_repeated`, `host_malformed`, `host_not_listed` | `details.host` |
| 403 | `ORIGIN_NOT_ALLOWED` | `origin_null`, `origin_repeated`, `origin_malformed`, `origin_not_listed` | `details.origin` |
| 403 | `CROSS_SITE_REQUEST` | `fetch_site_cross_site`, `fetch_site_same_site`, `fetch_site_none`, `fetch_site_invalid`, `no_fetch_metadata` | `details.sec_fetch_site` |

A refused websocket is closed with code 1008. The server logs each distinct refused value once as a
warning, up to 100, then logs "further refused requests are not logged" and stops logging them.

## What the guard cannot stop

* **Old browsers.** A browser that sends no `Sec-Fetch-Site` (older than Chrome 76, Firefox 90 or
  Safari 16.4): a page in it can still make the acting reads on `127.0.0.1` or `[::1]`. On every
  other address the read rule still holds, as long as no proxy rewrites `Host`.
* **A proxy that replaces `Host`**: see [Keep the client's `Host` at the
  proxy](#keep-the-clients-host-at-the-proxy).
* **Vite dev on a LAN address** (`npm run dev -- --host`): the proxy sends `Host: 127.0.0.1:8000`
  and the browser sends no Fetch Metadata to a plain-HTTP LAN address, so a page on another site
  passes the read rule through it. Vite checks `Host` itself, so a rebound name does not get
  through. Keep `npm run dev` on `localhost`.
* **Port 5173.** Any page served on port 5173 of this machine passes as a dev origin.
* **Safari** was not tested; its behaviour rests on the web standards.
* **Programs.** Local programs, a bot's agent and, with `--allow-remote`, LAN devices are not
  stopped: there is no login.

## Upgrade older installs and images

A server from before this guard checks neither `Host` nor `Origin`. You can tell from the startup
output of local `vth serve` (without `--remote`; `pbt serve` on an install from before the rename): <!-- legacy name until 0.3.0 -->
such a server prints no `answers to:` line there. `vth ui` and remote mode never print the line. On such a server, a page on another site can upload
or replace a dataset, sync the data store and cancel jobs, and a page that rebinds a name to your
machine can run any gateway command.
With FastAPI below 0.132, which reads a body with no content type as JSON, any web page can also
run any gateway command with one `POST`, no rebinding needed.

The package now requires `fastapi>=0.138`. 0.132 is the first release that refuses a JSON body
sent without a JSON content type, and 0.138 adds the route listing that the tests use to keep every
`GET` under `/api/` behind the read rule.

* **An install from source**: pull, then reinstall, which also upgrades FastAPI:

  ```bash
  pip install -e ".[dev]"
  python -c "import fastapi; print(fastapi.__version__)"   # 0.138 or later
  ```

* **A container image**: the image installs FastAPI when it is built, so rebuild it from the new
  source and restart:

  ```bash
  docker compose build --no-cache
  docker compose up -d
  docker compose run --rm app python -c "import fastapi; print(fastapi.__version__)"
  ```

  Behind Traefik, restart with both files and `VT_TRAEFIK_HOST`
  ([LAN, containers and proxies](#lan-containers-and-proxies)). A plain `docker compose up -d` loads
  only `compose.yaml`, so it recreates the server without the Traefik route. In place of that line,
  run:

  ```bash
  VT_TRAEFIK_HOST=vth.example.test docker compose -f compose.yaml -f compose.traefik.yaml up -d
  ```

# Add a connector

Sources: [Spec 34](../specs/34_SANDBOX_LIVE_SPLIT.md) sections 3, 6, 7, 9 and 12; [Spec 33](../specs/33_LIVE_CONNECTORS.md)
for the contract, errors and guard; [Spec 19](../specs/19_CODING_RULES.md) for layering.

A venue is written **once** and is two connectors, one per environment. Core ships its sandbox
connector, `<id>-sandbox`, in `vector_trading/connectors/venues/<id>/`; the live connector, `<id>`,
ships in a separate distribution that imports the core base and is never a second copy of the
mapping. A venue without a sandbox API has only the live connector, a whole connector with
`environments=(LIVE,)`. Here `<id>` is the venue id.

A venue connector serves exactly one environment, and its id ends with `-sandbox` exactly when that
environment is `SANDBOX`. Registration refuses any other combination with `CONNECTOR_CONFIG` naming
the module (the in-memory fakes alone serve both).

```
venues/<id>/wire.py      sealed: hosts, markers, sign, parsers, statuses, errors, fills cursor
venues/<id>/base.py      <V>Base(VenueBase): the flow both halves inherit (never registered)
venues/<id>/sandbox.py   <V>Sandbox(<V>Base): id "<id>-sandbox", version, capabilities,
                         base_urls[SANDBOX]
venues/<id>/testing.py   the mock transport and the ContractCase
```

## 1. Pick the shape

| The venue has | Render | Ships where |
|---|---|---|
| a sandbox API on a distinct host, or a shared host with a marker header | `--mode sandbox` | core |
| both a sandbox and a live API | `--mode both` | core half in core, live half in the external distribution |
| a live API only (no sandbox) | `--mode live` | the external distribution; one self-contained `client.py`, `environments=(LIVE,)` |

The mode is a render flag, not a second input: one `venue.toml` describes what both halves share.
A shared host with no marker is the OKX failure and a blocking review finding; quote the host
table from the venue's documentation.

## 2. Render the skeleton

```sh
python scripts/render_venue_template.py --mode sandbox|live|both --venue <id> --out /tmp/<id>
```

Then copy the files to their destination:

| Mode | Rendered | Destination |
|---|---|---|
| `sandbox` | `<id>/{__init__,wire,base,sandbox,testing}.py`, `NOTES.md` | `vector_trading/connectors/venues/<id>/` |
| `both` | `core/<id>/…` | as `sandbox` |
| | `external/<id>_live/{client,testing}.py` | the external distribution's `<id>/{live,testing}.py` |
| `live` | `<id>/{client,testing}.py` | the external distribution's `<id>/{live,testing}.py` |

Every rendered file carries the requirement tags of [venue-template/REQUIREMENTS.md](venue-template/REQUIREMENTS.md);
keep them. `python scripts/render_venue_template.py --mode both --venue <id> --out DIR` is
deterministic, so the rendered tree can be reviewed as a diff.

## 3. Fill it in

1. `venue.toml`: `id`, `name`, `version`, `description`, `environments`, `hosts` for **both**
   environments, `base_urls`, `markers`, `capabilities` and the wire path. The renderer refuses
   `both` with an empty `hosts.LIVE` and `sandbox` with a shared host and no marker; it cannot
   see a false empty `hosts.LIVE`, so the review quotes the documentation.
2. `wire.py`: the signing canonical string, every response field name in the `parse_*`
   functions, the venue's status words, its error codes in `ERROR_TABLE`, and the fills-cursor
   shape and its MAC/prefix. This module is pure: no `httpx`, no clock, no disk.
3. `base.py`: request paths, bodies and query names, the response envelope and the doctor calls.
4. `testing.py`: response rows and error rows from the venue's documentation, plus the probe rows
   the contract suite needs (an unknown status word, an unknown order, an attribution fill).
5. The half: only `id` (`<id>-sandbox` for `SANDBOX`, `<id>` for `LIVE`), `name`, `version`,
   `description`, `fields`, `auth_steps`, `capabilities` (one environment) and `base_urls` for
   its environment.

## 4. What is sealed and what a half may override

Spec 34 section 6, in one sentence: **the mapping is written once in core; the half is written
once per environment and owns any behaviour that differs.**

| Layer | Rule |
|---|---|
| Sealed | `sign`, every `parse_*`, `map_status`, `map_error` / `ERROR_TABLE` and the fills-cursor rule are defined in `wire.py` and nowhere else. A half that redefines one fails behaviour 27.
| Inherited and overridable | `connect`, `auth`, `refresh`, `instruments`, `constraints`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`, `doctor`, `request_headers` are inherited. A half overrides one only where the venue genuinely differs, and carries a test that exercises the override.
| Hosts and markers | A half does not narrow `hosts` or `sandbox_headers` (C14). Both are class attributes of `<V>Base`, from `wire.HOSTS` and `wire.MARKERS`; a narrowing is `CONNECTOR_CONFIG` at registration.
| Host fence | The base builds each request, passes it to `require_sandbox_host` and only then sends it, without following redirects. For a `SANDBOX` connection any host outside `hosts[SANDBOX]`, a scheme other than `https`, or a shared host without every marker is `CONNECTOR_CONFIG` before a socket opens (section 12.5). A base with a second send path must call it there too.
| Event stream (optional) | With `supports_stream` a connector has the four methods of `StreamsEvents` and names its WebSocket hosts in `stream_hosts`. They return words and open nothing; the core opens the socket and an event only starts a read ([Spec 33](../specs/33_LIVE_CONNECTORS.md) section 14.12).
| Constructor | The `Connector` constructor refuses a `config.environment` outside `capabilities.environments` with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` and `details.served`; the registry keys a class by `(id, environment)` (C15).
| Contract revision | A half written for the split declares `contract_revision = CONTRACT_REVISION` (2). The registry refuses a class above core's revision ("built for a newer core") and below `MIN_CONTRACT_REVISION` ("too old").
| No network in CI | `make check` is network-free: the contract case runs the half over `httpx.MockTransport`, never a socket.

A sandbox half declares both host tables; an empty `hosts.LIVE` is legal only when the sandbox
host is distinct. A LIVE-only class declares `environments=(LIVE,)`, a non-empty `hosts.LIVE`,
`base_urls[LIVE]` and an empty `sandbox_headers` (the SSI shape).

## 5. Register and prove it

- A core sandbox connector is registered by the built-in discovery of
  `vector_trading/connectors/registry.py`; an external connector registers on its class, and its
  distribution lists an entry point in group `vector_trading.connectors` (or tests use
  `VT_CONNECTORS=module:Class`).
- When a venue's live connector ships, add its id to `KNOWN_LIVE` and `LIVE_NAMES` in
  `vector_trading/connectors/venues/__init__.py`, so it is listed with its install step before the
  package is installed. `registry.LEGACY_SANDBOX` gains nothing: it only serves accounts made
  before the sandbox connectors.
- Two classes on one `(id, environment)` key fail `discover()` naming both modules; the fix is to
  upgrade the package, never to pick a winner.
- Run the generated `testing.py` in the half's own suite, then `make check`. The suite includes
  behaviours 22 (hosts and markers), 27 (one copy of the mapping), 28 (the environment fence) and, for a
  connector with a stream, 32 (its words).
- `vth connectors show <id>-sandbox` prints the kind, venue and module that serves it.
  `vth connectors add <id>-sandbox --account a` takes the connector's environment; an `--env` that
  disagrees, or `add <id>` without the live package, raises `CONNECTOR_ENVIRONMENT_UNAVAILABLE`
  with zero network and says which connector to use or which distribution to install.
- Delete nothing from the template because it "looks unused": every `# REQ:` tag has a mutation
  case in `tests/python/test_venue_template.py`, and deleting a tagged line turns the generated
  suite red on the behaviour that names it.

## 6. Checklist before review

- [ ] The host table is quoted from the venue's documentation; a shared host declares its marker.
- [ ] The sandbox connector's id is `<id>-sandbox`, and every request it sends passes
      `require_sandbox_host` first.
- [ ] `wire.py` is the only file with `def sign`, the parsers, the status/error tables and the
      cursor rule.
- [ ] No credential, URL, header, body or venue message appears in a log line, an error's
      `details`, a model, the audit or a descriptor.
- [ ] Every venue string is scrubbed at the parse boundary (`bounded`).
- [ ] A fill is bound only by the venue's own order id; an unattributable fill leaves the order
      `UNKNOWN` and a cancel sends nothing.
- [ ] The half overrides a flow method only with a test that turns red when the override's body is
      mutated.
- [ ] The generated `testing.py` (or the venue's equivalent) is green, and `make check` passes.

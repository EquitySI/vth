# Spec 34: Sandbox and Live Halves

| | |
|---|---|
| **Status** | Ready. Replaces D3 of [Spec 33](33_LIVE_CONNECTORS.md) and amends its sections 1, 6, 7, 9, 10 and 13. A change needs a CCR (section 11). Section 12 is built: sandbox connectors are their own connectors ([D-115](24_DECISIONS_AND_OPEN_QUESTIONS.md), CCR-34-3). Its section 12.7, the sandbox connectors of the new venues ([D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md)), is planned, not built. Section 13 is built: every venue connector is a plugin and core ships none ([D-153](24_DECISIONS_AND_OPEN_QUESTIONS.md), CCR-34-6). |
| **Milestone** | M6 |
| **Code** | `vector_trading/connectors/venues/` (`__init__.py`, `fence.py`, `split.py`, `table.py`), `docs/venue-template/`, `scripts/render_venue_template.py` |
| **Amends** | [Spec 33](33_LIVE_CONNECTORS.md) D3 (replaced by D13), [Spec 19](19_CODING_RULES.md) section 3 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 (the carve-out widens to sandbox halves) |
| **Related** | [Spec 33](33_LIVE_CONNECTORS.md) sections 2 to 9, [Spec 20](20_TESTING_AND_QUALITY.md), [Spec 21](21_TEAM_WORKFLOW.md), [Spec 35](35_EXECUTION_MODEL.md) |

---

> Core ships no connector of a venue ([D-153](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Where sections 1 to 12
> still speak of a sandbox half, a base or a wire module in core, section 13 holds: that code is in the
> plugin of the connector.

## 1. Goal and non-goals

Spec 33 ships one `Connector` class per venue id and one rule: no venue in core (D3). This spec
replaces that rule with the **half model**: core ships the sandbox half of every venue that has a
sandbox API, an external package ships the live half, and both halves descend from one per-venue base
whose mapping is written once. The addressable unit does not change: an account is still
`<connector>:<account>` with an `environment` (D6), and every order still passes the service guard (D8).

The change is packaging, not behaviour. A merged venue's requests, parses, statuses, error codes and
audit rows stay identical; the only observable differences are which environments an id serves and the
`halves` field that says which class answered.

| Term | Meaning |
|---|---|
| **venue** | one trading API: `binance`, `okx`, `dnse`, `ssi` today |
| **half** | the class that serves exactly one `Environment` of a venue |
| **base** | `<V>Base`, the per-venue class that holds the flow both halves inherit |
| **wire** | `<venue>/wire.py`, the pure per-venue module that holds the mapping (section 6) |
| **whole connector** | a venue whose one class serves every environment it has (SSI: `(LIVE,)`) |

Non-goals: no live half, live credential flow or live-venue test in this repository after CNX-04; no
second copy of any venue's mapping; no change to D6, D8, D9 or D10; no new order type, time in force or
model field except the additive `halves` document; no change to the `fake` connectors beyond running
behaviours 27 and 28.

## 2. Decision D13

| ID | Decision |
|---|---|
| D13 | **Core ships the sandbox half of every venue that has one; an external package ships the live half; each venue is written once.** A venue is one core `<V>Base` whose `wire.py` owns signing, parsing, status mapping, the error table and the fills cursor. A half declares only what differs by environment. The mapping is written once in core; the half is written once per environment and owns any behaviour that differs (section 6). The registry keys a class by `(id, Environment)` (C15). Each half is a connector of its own: `<venue>-sandbox` in core, `<venue>` in the package ([D-115](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 12). **Where the sandbox half ships is replaced by D-153 (section 13):** in a plugin, as the live half does. |

D13 replaces D3 of Spec 33. D3's "no venue in core" is false from CNX-02b onward; its intent — one
implementation per venue and a network-free `make check` — survives in the half rule. **C13 stays**:
host tables and sandbox markers are unchanged.

### 2.1 Two implementations, two ids (D-115)

- **One environment each.** The registry maps `(id, Environment) -> class` (C15). `binance-sandbox`
  registers `(binance-sandbox, SANDBOX)` and the package registers `(binance, LIVE)`. Registration
  refuses a venue class that declares two environments, or whose id does not end with `-sandbox`
  exactly when it serves `SANDBOX` (section 12.2). `register(cls)` writes one key per entry of
  `cls.capabilities.environments`, which only a test connector (`fake`, `fake-*` on the fakes' base)
  has two of; registering the same class again is a no-op.
- **Order.** Built-ins, then entry points of group `vector_trading.connectors` sorted by name, then
  `VT_CONNECTORS`, which takes no id of the order table (section 13.2). Order never picks a winner
  between classes; it only fixes which module an error names first.
- **Overlap** (two classes on one key): `discover()` raises `CONNECTOR_CONFIG` naming both modules,
  the key and the fix ("upgrade the package"). Silence would leave a dead copy inside one process, so
  the failure is loud on purpose. An older package that registers a venue id for `SANDBOX` is refused
  by the id rule with the same fix.
- **Only one installed.** The missing environment raises `ConnectorEnvironmentUnavailable`, code
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE` (C16), with `details: {connector_id, environment, served,
  install}`. `served` is the sorted list of environments the id does serve; `install` is the
  distribution that ships the live connector, taken from the data table `venues.KNOWN_LIVE`, or `null`.
- **A LIVE account never gets a sandbox class.** `ConnectorService.add_account`,
  `ConnectorService._connector` and `registry.get` resolve `(id, document.environment)`; the
  `Connector` constructor keeps its fence: a `config.environment` outside
  `capabilities.environments` raises `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `served` naming the
  class's own environments. Refusing at `add` is zero network. Three checks serve one rule because the
  class chosen at `add`, at `get` and at construction must agree.
- **Replaced: one id with two halves.** Its reason against distinct ids was that promoting an account
  renames `<connector>:<account>` and orphans the credential file, the halt file and the audit. No
  account is promoted now (section 12.2), and an account made before the split keeps its name through
  a fixed alias (section 12.4), so nothing is renamed.

### 2.2 Surfaces (C17)

`describe_all()` returns one row per id, and one for each live connector of `venues.KNOWN_LIVE` that
is not installed. A venue row has one half; only the fakes have two. The row's descriptor fields come
from the core half when the id has one, else from the external half; `capabilities.environments` is
the union of the halves. Halves of one id must agree on `name`, `description`, `fields`, `auth_steps` and every capability except
`environments`; a disagreement is `CONNECTOR_CONFIG` naming both modules and the attribute. Each row
gains:

```json
"halves": [
  {"environment": "SANDBOX", "side": "external",
   "module": "vth.community_equitysi.okx_sandbox", "version": "0.1.0"}
]
```

The list is sorted by `environment` (`SANDBOX` before `LIVE`). `side` is `core` when the class's
module is under `vector_trading.connectors` (the fakes included), else `external`; the module path
decides, not how the class was loaded, so a test half loaded through `VT_CONNECTORS` is `external`.

`vth connectors show <id>` prints one line per half with its environment, side, module and version.
`vth connectors doctor` gains a `half` check: which module answered for the account's environment, and
whether it is the class `describe_all()` reports for that key. The additive field changes
`vt.connectors.list.v1`, `.show.v1` and `.doctor.v1` (C17); no existing key changes.

Each row also gains `kind`, `venue`, `installed` and `install` (section 12.3). A row of a connector
that is not installed carries every key, empty where only the package could say (`version`, `fields`,
`auth_steps`, `halves`). `vth connectors list` shows kind, venue and installed, and `show` also what to
install. For an account made before the split, `vth connectors doctor` adds the `legacy` check
(section 12.4).

## 3. Half declaration (C14)

A half serves exactly `capabilities.environments`; that tuple is the declaration the registry reads.
The host tables describe the venue, not the half, so they stay complete for both environments:

- `hosts` names every host the venue has, keyed by environment, and `sandbox_headers` names its marker
  or markers. Both live on `<V>Base` (from `wire.HOSTS` and `wire.MARKERS`) and a half does not
  override them. `base_urls` may hold only the half's environment.
- The failure this prevents: an OKX sandbox half that declares only `hosts[SANDBOX]` sees no
  `hosts[LIVE]` entry, so the base class treats the demo host as distinct and the marker rule of C13
  silently switches off. Requests then reach production without `x-simulated-trading`.
- A whole connector with no sandbox (the SSI shape) declares `environments=(LIVE,)`, a non-empty
  `hosts[LIVE]`, `base_urls[LIVE]` and an empty `sandbox_headers`; there is no base class to inherit.
- A half whose `hosts` or `sandbox_headers` differs from its base is `CONNECTOR_CONFIG` at registration
  naming the attribute and both modules. The rule is one comparison, and it is the only thing that
  keeps C13 true across a split.

A sandbox-only mode may leave `hosts[LIVE]` empty only when the sandbox host is distinct and no live
half exists yet (section 7). A false empty entry is a lie no local check can see, so the review
checklist asks for the venue's host table to be quoted from its documentation.

## 4. Registry resolution (C15)

| Function | Rule |
|---|---|
| `register(cls)` | Validates the class, the id rule of section 12.2 included, then writes one key `(cls.id, env)` per entry of `cls.capabilities.environments`. The same class on a key it already owns is a no-op. A different class on any of those keys is `CONNECTOR_CONFIG` naming both modules, the key and the fix. |
| `discover()` | Built-ins, then entry points of group `vector_trading.connectors` sorted by name, then `VT_CONNECTORS`, whose entry with an id of the order table is `CONNECTOR_CONFIG` (section 13.2); returns `dict[tuple[str, Environment], type[Connector]]`. Idempotent. A plugin that cannot load is left out and listed with its error ([Spec 33](33_LIVE_CONNECTORS.md) section 7). |
| `resolve(id, environment)` | The class on that key; a missing key raises `ConnectorEnvironmentUnavailable` (C16) when the id is a venue's (`KNOWN_LIVE`) or is known in another environment, and `ConnectorNotFound` listing the known ids otherwise. The returned class is guaranteed to advertise `environment` in `capabilities.environments`. It never follows the alias. `resolve_in` is the same over a given class map. |
| `resolve_account(id, environment)` | The class of a **stored account document**, and the only place the alias of section 12.4 applies: a venue id with `SANDBOX` gets the class of the venue's sandbox connector under its old id, when the plugin of that connector is installed. Anything else resolves as `resolve` does. |
| `default_environment(id)` | The environment a connector gives a new account: the one it serves (`SANDBOX` for a fake), `LIVE` for a venue id that is not installed, else `ConnectorNotFound`. |
| `get(id, config)` | `resolve(config.connector_id, config.environment)`, then build the instance. The no-config form is introspection only and uses `default_environment`. |
| `describe_all()` | One row per id, sorted, with `halves` and the fields of section 12.3. |
| `fill_venue(id)` | The venue whose fill-claim rules an account follows (Spec 33 section 5.7): a sandbox connector's venue, read from the fixed table `VENUE_OF` and never cut from the id; any other id unchanged, but `dnse-lightspeed-api-v2-sandbox`, a plugin on the DNSE sandbox, follows `dnse`. |

Callers that change with the key:

| Caller | Change |
|---|---|
| `ConnectorService._connector_class` | `resolve_account(connector_id, environment)`; `_document`, `_view`, `_connector` and `_authenticated` pass `document.environment`. |
| `ConnectorService.add_account` | `resolve_in`, never the alias; with no environment given it takes `default_environment`. |
| `ConnectorService._connector` | Resolves with the document's environment, so a cached connector from the other environment is dropped first (as today) and cannot answer. |
| `vector_trading/cli/commands/connectors.py` | `_classes()` groups by id for `list`/`show`; `add` resolves strictly; an account command uses `resolve_account(id, document.environment)`. |
| `vector_trading/cli/commands/export_act.py` | A grant reads the account's `tifs` through `resolve_account`. |
| `vector_trading/server/routes/connectors.py` | The same resolution for every account route; a route that builds a class from an id alone is removed. |

`get_account`, `accounts` and every read path keep working when only one half is installed: they use
the document's environment, so the error, when it comes, names the missing half rather than the id.

## 5. Errors and surfaces (C16)

| Class | `error.code` | Exit | API status | `details` |
|---|---|---|---|---|
| `ConnectorEnvironmentUnavailable` | `CONNECTOR_ENVIRONMENT_UNAVAILABLE` | 1 | 422 | `connector_id`, `environment`, `served` (sorted `list[str]`), `install` (distribution name or `null`) |

- The message says which half is missing, which environments the id serves and what to install when
  `install` is non-null. For a venue's own ids it names the connector to use: "connector 'binance'
  serves LIVE, not SANDBOX; for a test account use 'binance-sandbox'.", "connector 'binance-sandbox'
  serves SANDBOX, not LIVE; for a live account use 'binance'." or "connector 'binance' is not
  installed. Install 'vector-trading-connectors' at the PC's terminal for LIVE, or use
  'binance-sandbox' for a test account." The constructor's message ends with the same advice; for a
  SANDBOX request no message names a LIVE account.
- The error is raised by `resolve`, by `get`, by `add_account` and by the `Connector` constructor. All
  four carry the same `details`; only the message's first clause differs ("no LIVE half" versus
  "class ... serves SANDBOX only"). An unknown id is `CONNECTOR_NOT_FOUND`, not this error; a venue
  id of `KNOWN_LIVE` is known even when its package is not installed.
- `served` is computed from the registry, except at the constructor fence, where it is the class's own
  `capabilities.environments`. For a live connector that is not installed it is empty when `LIVE` was
  asked for and `["LIVE"]` when `SANDBOX` was.
- `install` is a **data** lookup: `venues.KNOWN_LIVE[id]` for `LIVE`, else `null`. The module that
  holds the table imports nothing from the distribution; with nothing installed, the hint still names
  it (section 11).
- The CLI and API report `error.code`, not the class name (Spec 33 section 6). `vth connectors list`,
  `show` and `doctor` name the half that answered; a missing half is never rendered as an empty row.

## 6. Shared code boundary

The layout in a plugin (section 13):

```
src/vth/community_<owner>/<package>/connector.py
src/vth/community_<owner>/<package>/_<venue>/wire.py
src/vth/community_<owner>/<package>/_<venue>/base.py
src/vth/community_<owner>/<package>/_<venue>/testing.py
```

`wire.py` is pure (no `httpx`, no clock, no disk) and is the **only** definition of `sign`, every
`parse_*`, `map_status`, `map_error` / `ERROR_TABLE`, the fills-cursor rule and the `HOSTS` / `MARKERS`
data. `base.py` holds `<V>Base(VenueBase)`: `connect`, `auth`, `refresh`, `instruments`,
`constraints`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`, `doctor` and
`request_headers`. It is never registered. `connector.py` holds the half: `<V>Sandbox(<V>Base)`, which
declares `id`, `version`, `capabilities` (with `environments=(SANDBOX,)`) and `base_urls[SANDBOX]`, or
`<V>Live(<V>Base)` with `environments=(LIVE,)`.

The rule, in one sentence: **the mapping is written once per plugin; the half is written once per
environment and owns any behaviour that differs.** The two plugins of a venue carry the same files in
their `_<venue>/` folders.

| Layer | Rule | Proof |
|---|---|---|
| Sealed | `sign`, every `parse_*`, `map_status`, `map_error` / `ERROR_TABLE` and the fills-cursor rule may not be redefined by a half. | AST: each name is defined in exactly one module of the venue's import graph (behaviour 27). A half that redefines `sign` fails the suite hard; the guarantee is that check, not a subclass hook. |
| Inheritable and overridable | The flow — `connect`, `auth`, `refresh`, `instruments`, `constraints`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`, `doctor`, `request_headers` — is inherited by default and may be overridden by a half that differs. | The overridden class runs the full contract suite. A half that overrides `submit` must carry a test that exercises the override; a mutation in the override turns that test red. An override byte-identical to the base is a review flag, not a rule. |
| Hosts and markers | C14: a half does not narrow `hosts` or `sandbox_headers`. | Behaviour 22 in the plugin's suite, and the template's mutation test (section 7). |

`request_headers` is overridable, but C13 still applies: an override that drops a declared marker fails
behaviour 22, and a `LIVE` override that adds one fails 22c. The constructor's marker check is not a
substitute for the override's own test.

Rejected: **wire-only sharing with each half writing its own flow.** It duplicates D9 attribution, the
reconciliation calls and the host/marker plumbing per venue (about 40 KB per venue in the prototype)
and is exactly the divergence this epic forbids. The flow is inherited; a half overrides only where the
venue genuinely differs, and that override is a tested review item.

## 7. The template

`docs/venue-template/` is one source for the plugins of both environments:

```
docs/venue-template/venue.toml      the one input: id, name, version, hosts, markers, base URLs,
                                    capabilities, wire path, mode
docs/venue-template/wire.py.tmpl
docs/venue-template/base.py.tmpl
docs/venue-template/half.py.tmpl
docs/venue-template/testing.py.tmpl
docs/venue-template/NOTES.md.tmpl
docs/venue-template/test_contract.py.tmpl
docs/venue-template/pyproject.toml.tmpl
docs/venue-template/REQUIREMENTS.md
scripts/render_venue_template.py    --mode sandbox|live|both --venue <id> --owner <login> --out DIR
```

`DIR` is a checkout of the community repository or an empty folder. The script writes each plugin to its
place there, `connector/<login>/<connector id>/`, and refuses a folder inside `vector_trading`.

| Mode | Renders | Declares |
|---|---|---|
| `sandbox` | the plugin `<venue>-sandbox`: `wire.py`, `base.py`, `connector.py`, `testing.py`, a contract test, its `pyproject.toml` | `environments=(SANDBOX,)`, both host tables (live may be empty only when the sandbox host is distinct), `sandbox_headers`, `base_urls[SANDBOX]`, capabilities, the wire path |
| `live` | the plugin `<venue>` | `environments=(LIVE,)`, `hosts[LIVE]`, `base_urls[LIVE]`, empty `sandbox_headers`; the SSI shape |
| `both` | both plugins, with the same `_<venue>/` files | all of the above from one `venue.toml` |

The renderer refuses `both` without a non-empty `hosts[LIVE]` and refuses `sandbox` with a shared host
and no marker. The external package keeps a pointer to this directory; it keeps no copy of the template.
`docs/ADD_A_CONNECTOR.md` is rewritten against the three modes in CNX-03.

`tests/python/test_venue_template.py` is a mutation test. Every template line that carries a rule is
tagged `# REQ:<name>`, and each tag is a parametrized case: the test deletes that line, renders every
mode, runs the generated `ContractCase` in a subprocess and asserts the run is red **on the behaviour
that names the requirement** — marker rule -> 22, `request_headers` -> 22, host tables -> 22,
environment fence -> 28, `contract_revision` -> the registry gate. A tag whose deletion stays green
fails as "untested requirement". A fourth case asserts that a clean render of each mode is green and
that `REQUIREMENTS.md` lists exactly the tags found by the parser. The generated half inherits the
flow; the template has no example of a sealed-name override.

## 8. Versioning (C18)

- `vector_trading/connectors/base.py` exports `CONTRACT_REVISION = 2` and `MIN_CONTRACT_REVISION = 1`;
  `vector_trading/connectors/__init__.py` re-exports both.
- `Connector.contract_revision: ClassVar[int] = 1`; a class that omits it is revision 1. Both halves of
  one id report the same revision.
- The registry validates at registration: a class above `CONTRACT_REVISION` ("built for a newer core")
  or below `MIN_CONTRACT_REVISION` ("too old") is `CONNECTOR_CONFIG` naming the class's package, the
  class's number and core's number, with the fix ("upgrade the package" or "upgrade vector-trading").
- The compare is pure data: core reads an integer from the class and never imports the distribution to
  discover a version. There is no cycle, and a broken package cannot make core import it.
- Revision 2 is this split: the registry key changed and the environment fence became a named error. A
  revision-1 class is a whole connector (the fakes, SSI); it stays valid until `MIN_CONTRACT_REVISION`
  rises, which happens only with a CCR.

## 9. Migration

> The record of the first move, when the sandbox halves came into core. They left it again with section 13.

Today's venues are Binance, OKX, DNSE and SSI. Per venue:

| Venue | Moves to core | Stays external | Deleted from the external package |
|---|---|---|---|
| Binance | `errors.py`, `models.py`, `_sign` and the cursor MAC -> `wire.py`; `client.py` flow -> `base.py`; the testnet host in `HOSTS` and `base_urls[SANDBOX]`; fixtures, mock, `test_binance.py`, `NOTES.md` | `binance/live.py` (`BinanceLive`, `(LIVE,)`), the live `ContractCase` reusing core's mock | the sandbox half, testnet strings, its `network` tests (they move with the code) |
| OKX | the same; `x-simulated-trading` in `MARKERS` and the shared-host table are core only | `okx/live.py`; the live half declares no marker (22c) | the demo wiring |
| DNSE | `sign`, `map_error`, the parsers -> `wire.py`; the UAT host | `dnse/live.py` | the UAT host, the sandbox tests |
| SSI | nothing | everything: no `VenueBase`, `environments=(LIVE,)`; a `SANDBOX` account gets the named error with `served: [LIVE]` | nothing |

**Merge order.** Each step names the card that owns it and its proof. The card ids and their tracker
numbers: CNX-02a (#205), CNX-02b (#206), CNX-03 (#198), CNX-04 (card 20 in the external package's
tracker). No invented sub-cards:

1. **CNX-01** — this spec, doc-only. Proof: section 11's verify command and `make check`.
2. **CNX-02a** — core: the registry key, `CONNECTOR_ENVIRONMENT_UNAVAILABLE`,
   `contract_revision` and the two behaviour slots, `venues/__init__.py` — **no venue yet**. Proof:
   the contract suite is green for the fakes; `describe_all()` still lists exactly `fake`, `fake-otp`
   and `fake-shared`; two classes on one key fails loudly.
3. **CNX-02b** — core: the three sandbox halves and their `wire.py` / `base.py` / fixtures. Proof: each
   sandbox half passes `ConnectorContract`; `vth connectors add binance --account a --env live` raises
   the named error with zero network.
4. **CNX-03** — core: the template, renderer and mutation test. It lands **after CNX-02a and before
   CNX-04**, so the external PR renders from the final template. Proof: section 7's mutation test.
5. **CNX-04** (card 20 in the external package's tracker) — **one** PR merged right after CNX-02b:
   bump the core pin to the CNX-02b SHA, delete the sandbox code, add `live.py` per venue, declare
   `contract_revision = 2`. Proof: both halves of each venue are green at the same core head, and the
   grep below is empty.

Between steps 3 and 5 two copies exist in two repositories, but never in one process: an old external
package next to the new core fails `discover()` with the overlap error, and the new external package has
no sandbox class. The external package never pins core backwards; core never imports the package.

Proof after CNX-04 — **CNX-04's done-when carries this grep**, not only this spec:

```
grep -rn --exclude='test_*.py' "testnet\|sb-openapi\|x-simulated-trading\|hmac" <the external package>/{binance,okx,dnse}
```

is empty. The grep leaves out test modules: their independent HMAC vectors check core's signing and
stay. A second reviewer check: `vth connectors show binance-sandbox` prints a core SANDBOX line and
`show binance` an external LIVE line from the installed packages, at one `CONTRACT_REVISION`.

**The move to two ids (D-115).** Core renames its sandbox connectors to `<venue>-sandbox`; their class
names and module paths stay, so a package still imports its base and wire. The package's live classes
keep the venue id and declare `LIVE` only. No account is migrated: an account document written before
the move (a venue id with `SANDBOX`) is served through `LEGACY_SANDBOX` (section 12.4) and keeps its
credential file, send journal, audit, halt file, fill journal and order id prefix. A script that ran
`vth connectors add binance --env sandbox` now adds `binance-sandbox`.

CNX-02a/02b and CNX-03 own disjoint files: CNX-02a/02b own `venues/**`, `registry.py` and
`contract.py`; CNX-03 owns `docs/venue-template/**`, `scripts/render_venue_template.py`,
`docs/ADD_A_CONNECTOR.md` and `tests/python/test_venue_template.py`.

## 10. Contract suite additions (C19)

The suite asserts two more behaviours. Its other 26 are unchanged.

27. **Single source of the mapping.** For the connector under test, `sign`, every `parse_*`,
    `map_status`, `map_error` / `ERROR_TABLE` and the fills-cursor rule are each defined in exactly one
    module of the class's import graph; a second definition — in a subclass, a sibling module or a half
    — fails the probe. `contract.assert_single_source(cls)` runs the same check for an external
    package's own suite, so an external half cannot quietly define a parser. The AST scan covers
    the import graph of the class and every file of the folder its own package lives in (CCR-34-5); a half that redefines a
    sealed name fails hard here, not at import. The flow is not checked: a half overriding `submit` is
    legal, runs all 28 behaviours, and is expected to pass them.
28. **Environment fence.** Three probes, all with zero network. (a) `resolve(id, env)` returns only a
    class whose `capabilities.environments` contains `env`. (b) A class serving `SANDBOX` only, built
    with a `LIVE` config, raises `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `served == ["SANDBOX"]`. (c)
    With a live document, `ConnectorService.add_account` and the read paths raise before any request;
    the class handed to the constructor is the LIVE half, never the sandbox one. A shared-host sandbox
    class is still probed by 22c for the marker rule; 28 decides the environment, not the marker.

Spec 35's C22 adds behaviour 29 for `Quote`; it runs for every connector whose `supports_quote` is
true. A connector that does not support quotes is not skipped silently: it asserts the field is `False`
and that `quote()` returns `None`; the runtime's `EXEC_NO_QUOTE` is the refusal that follows.

## 11. Enforcement, CCR record and checklist

| Test | Proves |
|---|---|
| `tests/python/test_venue_halves.py::test_two_definitions_in_one_file_fail` | Behaviour 27's AST scan. A plugin's own suite runs it over the files of the plugin. |
| `::test_half_overriding_a_sealed_name_fails` | A deliberately wrong half that redefines `sign` is red on 27. |
| `::test_known_halves_is_data` | With nothing installed (the distribution is not importable in the test environment), the missing half's `details.install` still names it, and no external module was imported. |
| `tests/python/test_venue_template.py` | Section 7's mutation matrix, the host tables of C14 among them, and the clean-render case. |
| `tests/python/test_connector_registry.py` | The key, the overlap error, `resolve`, the `halves` field, the revision gates. |
| `tests/python/test_connector_contract.py` | Behaviours 27 and 28 for the fakes; `::test_a_class_that_overrides_submit_is_the_one_that_runs`: a class that overrides `submit` passes, and the override is what ran. |

| CCR | Change | Where |
|---|---|---|
| CCR-34-1 | The Python carve-out widens from the connector contract to `vector_trading/connectors/venues/`: wire mapping only, no risk, accounting or market rule. | [Spec 19](19_CODING_RULES.md) section 3 |
| CCR-34-2 | Sandbox halves are Python in core under `connectors/venues/`; the live half is an external package; the alpha-host seam keeps the same boundaries. | [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 |
| D3 replaced | Spec 33's "no venue in core" becomes D13; section 1, the error table, the registry, the suite count and the checklist follow. | [Spec 33](33_LIVE_CONNECTORS.md) sections 1, 2, 6, 7, 9, 10, 13 |
| CCR-34-3 | [D-115](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 12: a venue's sandbox connector is `<venue>-sandbox` and serves `SANDBOX` only; the venue id is the live connector. Registration enforces the id rule; `KNOWN_HALVES` becomes `KNOWN_LIVE`; connector rows gain `kind`, `venue`, `installed` and `install`; old accounts resolve through `LEGACY_SANDBOX`; a sandbox base refuses any other host before a socket opens; a `LIVE` account is refused over a sandbox's records. | Sections 2, 4, 5, 9 and 12; [Spec 33](33_LIVE_CONNECTORS.md) sections 1, 6, 13 |
| CCR-34-4 | [D-143](24_DECISIONS_AND_OPEN_QUESTIONS.md): Binance has a second sandbox connector, `binance-demo`, for Demo Trading. The id rule of 12.2 gains this one fixed id; `VENUE_OF` maps it to `binance`; nothing else of the split changes. | Section 12.8; [Spec 33](33_LIVE_CONNECTORS.md) sections 4, 13, 14 and 15.1 |
| CCR-34-5 | [D-148](24_DECISIONS_AND_OPEN_QUESTIONS.md) (#1189): the package that the order table names for a sandbox connector takes the place of the core's class; behaviour 27 also reads an external connector's own folder; `dnse-lightspeed-api-v2-sandbox` follows the fill rules of `dnse`. | Sections 4, 10 and 12.5; [Spec 33](33_LIVE_CONNECTORS.md) section 14.11 |
| CCR-34-6 | [D-153](24_DECISIONS_AND_OPEN_QUESTIONS.md) (#1192), section 13: core ships no connector of a venue. The sandbox connectors are plugins; their ids, the order table, the demo hosts, the venue table and `LEGACY_SANDBOX` stay as they are; the template writes a plugin. `VT_CONNECTORS` takes no id of the order table (13.2). The contract, the other rules of the registry and every stored file do not change; no contract revision bump. | Sections 2, 4, 6, 7, 10, 12 and 13; [Spec 33](33_LIVE_CONNECTORS.md) CCR-33-18 |

Checklist:

- [ ] `resolve(id, env)` never returns a class that does not advertise `env`; two classes on one key
  fail `discover()` naming both modules and the key.
- [ ] With no venue installed, `describe_all()` ids are exactly `fake`, `fake-otp` and `fake-shared`;
  each row carries two `halves` entries (`SANDBOX` and `LIVE`), both `side: "core"`.
- [ ] `vth connectors add binance:a --env live` with only core installed raises
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE`, sends nothing and sets `details.install` to the distribution.
- [ ] `grep -rn "def sign" vector_trading/connectors/venues/` finds nothing.
- [ ] A half that redefines `sign` fails behaviour 27; a half that overrides `submit` passes all 28 and
  its override is exercised by a test.
- [ ] Every template requirement is mutation-tested; a deleted tag turns its named behaviour red.
- [ ] The review quotes each venue's host table from its documentation; a shared host with no marker
  (the OKX failure) is a blocking finding, because no local check can see a false empty `hosts[LIVE]`.
- [ ] The external package declares `contract_revision = 2`; core accepts it, and a class above
  `CONTRACT_REVISION` is `CONNECTOR_CONFIG` naming the package.
- [ ] `make check` stays network-free.

## 12. Sandbox connectors are their own connectors (built, issue #583)

> Built ([D-115](24_DECISIONS_AND_OPEN_QUESTIONS.md), CCR-34-3). It replaces the "same id" rule of
> D13 (section 2.1) and, for venue connectors, D6 of [Spec 33](33_LIVE_CONNECTORS.md): the
> environment is a property of the connector, not a choice of the account. Where sections 1 to 11
> still speak of one id with two halves, this section holds. Section 12.7 is planned, not built.

### 12.1 The split

| | Sandbox connector | Live connector |
|---|---|---|
| What it reaches | the venue's test environment, test money only | the venue's real environment, real money |
| Id | `<venue>-sandbox`: `binance-sandbox`, `okx-sandbox`, `bybit-sandbox`, `dnse-sandbox`; and `binance-demo` (12.8) | `<venue>`: `binance`, `okx`, `bybit`, `dnse`, `ssi` |
| Environment | `SANDBOX` only | `LIVE` only |
| Where the code lives | in a plugin of its own (section 13), installed at the PC's terminal ([Spec 37](37_PLUGIN_PACKAGES.md)) | in the connector package (`vector-trading-connectors`), installed the same way |
| Found and added from | `vth connectors list` and the app's Add account once the plugin is installed; the venue table names its id before that | the same list once the package is installed; before that, listed as not installed with the install step |
| The live guard of Spec 33 D8 | a `max_order_value` cap to send, as today for `SANDBOX` | `live_enabled`, the caps, `caps_currency`, the halt file, the audit, as today for `LIVE` |

A venue is still written once (D13's intent): one `<V>Base` with its `wire.py` (signing, parsing,
status mapping, errors, the fills cursor), and each half is a class over it. A venue with no test environment (`ssi`) has only a
live connector.

The fakes (`fake`, `fake-otp`, `fake-shared`, `fake-no-echo`) stay test connectors that serve both
environments and reach no network; they are listed with `kind: "test"`.

### 12.2 Selection rule

- **One venue connector, one environment.** A venue connector class declares exactly one environment
  in `capabilities.environments`. The registry key stays `(id, environment)`: `binance-sandbox`
  registers `(binance-sandbox, SANDBOX)` and the live package registers `(binance, LIVE)`.
- **The name says it.** An id ends with `-sandbox`, or is `binance-demo` (12.8), exactly when its class
  serves `SANDBOX` only; registration refuses any other combination with `CONNECTOR_CONFIG` naming the
  module (the fakes are exempt, `kind: "test"`).
- **The account takes the connector's environment.** `vth connectors add <id> --account <name>`
  stores the connector's environment in the account document. `--env` stays accepted for scripts and
  must equal it; anything else is `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with the connector to use
  ("binance serves LIVE; for a test account use binance-sandbox").
- **No promotion.** An account never changes environment or connector. Going live is adding a new
  account on the live connector, with live keys: its own `<connector>:<account>` key, credential file,
  halt file, audit rows and order id prefix (D9). Nothing of the sandbox account carries over, so
  nothing can be repeated or orphaned.

### 12.3 What the lists and the app show

`describe_all()` and `vt.connectors.list.v1` gain three additive fields per row (`halves` stays, with
one entry):

| Field | Type | Meaning |
|---|---|---|
| `kind` | `"sandbox"`, `"live"` or `"test"` | from the id rule of 12.2 |
| `venue` | string | the venue the connector belongs to: `binance` for `binance`, `binance-sandbox` and `binance-demo` |
| `installed` | bool | false for a live connector named in `KNOWN_LIVE` (below) whose package is not installed |

```json
{"connectors": [
  {"id": "binance", "kind": "live", "venue": "binance", "installed": false, "name": "Binance Spot",
   "install": "vector-trading-connectors", "capabilities": {"environments": ["LIVE"]}, "halves": []},
  {"id": "binance-sandbox", "kind": "sandbox", "venue": "binance", "installed": true, "name": "Binance Spot (sandbox)",
   "install": null, "capabilities": {"environments": ["SANDBOX"], "order_types": ["MARKET", "LIMIT"]},
   "halves": [{"environment": "SANDBOX", "side": "external",
               "module": "vth.community_equitysi.binance_demo.sandbox", "version": "0.1.0"}]}]}
```

`venues.KNOWN_HALVES` becomes `venues.KNOWN_LIVE`, a data table from each live id to the distribution
that ships it, so a live connector that is not installed is still listed with its install step. The
app's Add account dialog shows two groups: **Sandbox (test money)**, every sandbox connector, and
**Live (real money)**, every live connector, the uninstalled ones disabled with "Install the
connector package at the PC's terminal" ([Spec 16](16_WEB_UI.md) section 18.18). The phone only
reads: each account shows a Sandbox or Live badge.

### 12.4 Accounts made before the split

An account document written before the split keeps its key, files and history. When its connector id
is a venue (`binance`) and its environment is `SANDBOX`, the registry resolves it to that venue's
sandbox connector through a fixed alias table (`LEGACY_SANDBOX = {"binance": "binance-sandbox", ...}`),
used only for such documents. Nothing is renamed: the credential file, the halt file, the audit and
the order id prefix stay as they are, so no order can be sent twice. `vth connectors doctor` shows a
`legacy` check ("made before the sandbox connectors; add a new account on binance-sandbox when
convenient"). A new account cannot use the alias: `vth connectors add binance --env sandbox` is refused
with the id to use. Rejected: renaming old accounts (it orphans the credential file, the halt file and
the audit and changes the order id prefix, the reasons section 2.1 gave against distinct ids).

Removing an account keeps its send journal, audit and fill journal, so `add_account` refuses a `LIVE`
account whose name already holds a sandbox's records, or records whose environment cannot be told (an
unreadable or damaged file, an audit row that does not say `LIVE`, a journal id with no `LIVE` send in
the audit, a fill whose `client_order_id` is not a `LIVE` send in the audit, an unreadable fill line, a
fill state with no fill), with `CONNECTOR_CONFIG` on field `account`: pick another account name. A live
account's own records do not refuse it, and no file is moved or deleted. A fill counts as the account's
own only when it names the core id. A venue may name it otherwise: OKX for a fill read by another
process (every id with a dash is sent as a digest), Binance the same for an id over 36 characters (or
outside letters, digits, `-` and `_`), DNSE for an order another session sent. A removed live account
with such a fill, or with a fill of an order placed at the venue, is refused under its own name and
needs a new name.

### 12.5 Safety: a sandbox connector never reaches a real account

1. **Environment fence.** A sandbox connector class serves `SANDBOX` only; the registry, `add_account`
   and the constructor refuse it any `LIVE` configuration (sections 2.1 and 4, unchanged).
2. **Hosts.** Every request of a sandbox connector goes to the venue's sandbox host, or to a host the
   venue shares between environments with the sandbox marker on that request (C13). Before sending,
   the base refuses a request of a sandbox connector to any other host with `CONNECTOR_CONFIG`; no
   socket is opened.
3. **Keys stay with their connector.** A credential is stored under its account and connector only.
   There is no command or screen that copies keys between accounts or turns a sandbox account into a
   live one (12.2).
4. **No venue code in vth.** vth ships no class that serves a real venue, in either environment
   (section 13). Registration asserts that every sandbox connector serves `SANDBOX` only and that its id
   ends with `-sandbox` or is `binance-demo`.
5. **The live guard is unchanged.** Every `LIVE` account goes through the guard of Spec 33 D8;
   nothing about a sandbox connector weakens it. Which connector may order at all is decided first, by
   the table of [Spec 33](33_LIVE_CONNECTORS.md) section 14.11.
6. **Tests stay offline.** As today: every automated test replays fixtures through a mock transport;
   a sandbox `network` test runs only by hand with sandbox keys ([Spec 33](33_LIVE_CONNECTORS.md)
   section 14.4, rule 1).

### 12.6 Tests

- `tests/python/test_venue_halves.py`: the id rule of 12.2 for every registered class; a sandbox
  connector refused for `LIVE` at `add`, `get` and the constructor; a request to a non-sandbox host
  refused with no socket; `KNOWN_LIVE` lists the live ids.
- `tests/python/test_connector_service.py`: `add --env` that disagrees with the connector; the legacy
  alias resolves an old `SANDBOX` document and refuses a new one.
- `tests/cli/test_connectors.py`: `kind`, `venue`, `installed` in `list` and `show`; `tests/python/test_connector_registry.py`: the id rule at registration.

### 12.7 The venues of D-116

> Planned, not built: no connector of these venues exists yet.

[D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md) adds venues on the same split ([Spec 33](33_LIVE_CONNECTORS.md)
section 15):

| Venue | Sandbox connector (vth) | Its only hosts | Live connector (package) |
|---|---|---|---|
| Alpaca Markets | `alpaca-sandbox` | `paper-api.alpaca.markets` | `alpaca` |
| Interactive Brokers | `ibkr-sandbox` | loopback (`127.0.0.1`, `::1`), with the paper account check of Spec 33 section 15.4 | `ibkr` |
| Bitget | `bitget-sandbox` | `api.bitget.com` with `paptrading: 1` on every request | `bitget` |
| Gate.io | `gate-sandbox` | `api-testnet.gateapi.io` | `gate` |
| HTX | none: no test environment | - | `htx` |

`KNOWN_LIVE` gains `alpaca`, `ibkr`, `bitget`, `gate` and `htx`, each when its venue's live connector ships,
so a planned venue is never listed as a connector to install. `LEGACY_SANDBOX` gains nothing, because
these venues have no account made before the split. A sandbox connector's hosts are data in its
class, checked by the base before any socket opens (12.5, rule 2). The contract suite also sends a request
aimed at the venue's live host and expects `CONNECTOR_CONFIG` with no socket. The Add account dialog lists
the new sandbox connectors under **Sandbox (test money)** and their live connectors under **Live (real
money)**, as in 12.3.

### 12.8 Binance's second test system: `binance-demo`

> Built ([D-143](24_DECISIONS_AND_OPEN_QUESTIONS.md), CCR-34-4, FINAL-34).

Binance runs two test systems for spot. They have separate accounts, keys and hosts, and a key of one is
refused by the other (`-2015`), so each has its own connector:

| | `binance-sandbox` | `binance-demo` |
|---|---|---|
| System | Spot Testnet | Demo Trading (Binance's "Demo Mode") |
| Its only host | `testnet.binance.vision` | `demo-api.binance.com` |
| Keys made at | `https://testnet.binance.vision` | `https://demo.binance.com/en/my/settings/api-management` |
| Prices | its own order book | similar to the live exchange's |

- **Same flow, own host table.** Both are in the plugin `equitysi/binance-demo`, over one base and one `wire.py`:
  the orders, statuses, errors and fills cursor are the ones of the testnet connector. Its `hosts` are
  `wire.DEMO_HOSTS`, so the testnet is a foreign host for it, and its host is foreign for
  `binance-sandbox`.
- **The host is a constant of the class.** A config that names any other `base_url` is
  `CONNECTOR_CONFIG` (field `base_url`). Every request, in demo-only mode or not, must be `https` to
  that host on port 443 with no user information, checked right before the send; redirects are not
  followed. No field, option or environment variable changes it.
- **The id is fixed in code** (`split.SECOND_SANDBOX`). Another `-demo` id that serves `SANDBOX` is
  refused, and so is a class that serves `LIVE` as `binance-demo`. `LEGACY_SANDBOX` gains nothing.
- **Only `/api/v3` paths are called.** Binance's Demo Mode page lists `https://demo-api.binance.com/api`
  and does not say whether `/sapi` paths exist there; vth calls none. There is no withdrawal in any
  connector.
- **A `-2015` answer** of either connector says that the two kinds of key differ and where each is made,
  with no key in the text.
- The venue table of Spec 33 section 15.5 keeps one sandbox id per venue, `binance-sandbox`.

## 13. Every venue connector is a plugin (built, issue #1192)

> Built ([D-153](24_DECISIONS_AND_OPEN_QUESTIONS.md), CCR-34-6). It replaces "core ships the sandbox half"
> of D13. The ids, the split of section 12 and the contract stay.

### 13.1 What core keeps

`vector_trading/connectors/venues/` holds four files and no code of a venue:

| File | Holds |
|---|---|
| `__init__.py` | `KNOWN_LIVE`, `LIVE_NAMES`, `SEALED`, `VenueBase` and the venue table's names |
| `fence.py` | the host fence of a sandbox connector (12.5) |
| `split.py` | the id rule, `LEGACY_SANDBOX`, `VENUE_OF`, the messages of a missing connector |
| `table.py` | `VENUES` ([Spec 33](33_LIVE_CONNECTORS.md) section 15.5) |

Core registers the fakes only. These facts about a venue stay in core, as data, because they decide over an
order or over a file that exists: the order table `ORDER_ROWS` and the demo hosts of `demo_guard.py`
(Spec 33 sections 14.7 and 14.11), and the rules by id of the fill journal, of the check of fills against
an account, and of the names of environment variables (`fill_journal.py`, `drift_fills.py`,
`env_aliases.py`).

### 13.2 Which plugin serves which id

The package of the id's row in `ORDER_ROWS`, proved by its install, or nobody. A class with such an id in a
module of core, or in another package, is not served. `VT_CONNECTORS` registers no such id, with or without
the plugin: the entry is `CONNECTOR_CONFIG`, which names the id and the package to install. `binance-sandbox` and `binance-demo` are both in
`equitysi/binance-demo`; `okx-sandbox`, `bybit-sandbox` and `dnse-sandbox` are each in the plugin of that name.

### 13.3 An account whose plugin is not installed

- It is listed as not available with the name of its plugin (Spec 33 section 9, `unavailable`).
- An order, a cancel, a sign-in and every read end with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` and
  `details.install`, and send nothing. The message is the one of [Spec 37](37_PLUGIN_PACKAGES.md)
  section 16: `Run: vth plugins install equitysi/<name>`.
- Nothing of the account changes. Neither an upgrade of vth, nor a list, nor the install writes into the
  account's files, so its caps, its halt, its send journal, its audit and its fill journal hold as before.
  Once the plugin is installed the account works, with no new sign-in while its stored session is valid.
- vth installs no plugin by itself. `vth plugins install --missing` offers the ones a home uses.

### 13.4 An older live package

`vector-trading-connectors` before 0.2.0 builds on modules that core does not have any more. It is not
loaded; it is listed with an error that names its installed version, "vector-trading-connectors 0.1.1
needs 0.2.0 or later with this vth. Run: vth plugins update equitysi/connectors", and every other plugin
loads.

### 13.5 Tests

The rules `REM-R1` to `REM-R7` are in [Spec 43](43_LOGIC_PROOF.md) section 3.16.
`tests/python/test_core_without_venues.py` opens a home that the last version with venue code wrote
(`tests/golden/home_before_plugins/`), without the plugins and with them. The wire tests of a venue are in
its plugin; core tests the service, the journals and the surfaces with a made-up venue
(`tests/python/venue_double.py`).

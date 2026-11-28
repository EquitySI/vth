# Spec 34: Sandbox and Live Halves

| | |
|---|---|
| **Status** | Ready. Replaces D3 of [Spec 33](33_LIVE_CONNECTORS.md) and amends its sections 1, 6, 7, 9, 10 and 13. A change needs a CCR (section 11). |
| **Milestone** | M6 |
| **Code** | `vector_trading/connectors/venues/` (`__init__.py`, `<venue>/{wire,base,sandbox,testing}.py`, `<venue>/fixtures/`), `docs/venue-template/`, `scripts/render_venue_template.py` |
| **Amends** | [Spec 33](33_LIVE_CONNECTORS.md) D3 (replaced by D13), [Spec 19](19_CODING_RULES.md) section 3 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 (the carve-out widens to sandbox halves) |
| **Related** | [Spec 33](33_LIVE_CONNECTORS.md) sections 2 to 9, [Spec 20](20_TESTING_AND_QUALITY.md), [Spec 21](21_TEAM_WORKFLOW.md), [Spec 35](35_EXECUTION_MODEL.md) |

---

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
| D13 | **Core ships the sandbox half of every venue that has one; an external package ships the live half; each venue is written once.** A venue is one core `<V>Base` whose `wire.py` owns signing, parsing, status mapping, the error table and the fills cursor. A half declares only what differs by environment. The mapping is written once in core; the half is written once per environment and owns any behaviour that differs (section 6). The registry keys a class by `(id, Environment)` (C15). |

D13 replaces D3 of Spec 33. D3's "no venue in core" is false from CNX-02b onward; its intent — one
implementation per venue and a network-free `make check` — survives in the half rule. **C13 stays**:
host tables and sandbox markers are unchanged.

### 2.1 Two implementations, one id

- **Same id.** The registry maps `(id, Environment) -> class` (C15). `register(cls)` writes one key per
  entry of `cls.capabilities.environments`; registering the same class again is a no-op.
- **Order.** Built-ins, then entry points of group `vector_trading.connectors` sorted by name, then
  `VT_CONNECTORS`. Order never picks a winner between classes; it only fixes which module an error names
  first.
- **Both installed, disjoint environments.** `resolve("binance", SANDBOX)` is the core half;
  `resolve("binance", LIVE)` is the external half. Each class serves only its own environment.
- **Overlap** (an external package that still declares both environments next to the core half):
  `discover()` raises `CONNECTOR_CONFIG` naming both modules, the key and the fix ("upgrade the
  package"). Silence would leave a dead copy inside one process, so the failure is loud on purpose.
- **Only one installed.** The missing environment raises `ConnectorEnvironmentUnavailable`, code
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE` (C16), with `details: {connector_id, environment, served,
  install}`. `served` is the sorted list of environments the id does serve; `install` is the
  distribution that ships the half, taken from the data table `venues.KNOWN_HALVES`, or `null`.
- **A LIVE account never gets a sandbox class.** `ConnectorService.add_account`,
  `ConnectorService._connector` and `registry.get` resolve `(id, document.environment)`; the
  `Connector` constructor keeps its fence: a `config.environment` outside
  `capabilities.environments` raises `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `served` naming the
  class's own environments. Refusing at `add` is zero network. Three checks serve one rule because the
  class chosen at `add`, at `get` and at construction must agree.
- **Rejected: distinct ids (`binance-sandbox`).** Cost: promoting an account to live renames
  `<connector>:<account>`, which orphans the credential file, the halt file and the order audit, and
  changes the D9 id prefix `<connector>-<account>-...`, so a rerun after promotion repeats nothing and
  double-sends. It also needs a second guard for "LIVE account pointed at the sandbox id", and it
  contradicts D6 (environment is an account attribute) and the epic's done-line. Same id wins.

### 2.2 Surfaces (C17)

`describe_all()` returns one row per id. The row's descriptor fields come from the core half when the
id has one, else from the external half; `capabilities.environments` is the union of the halves. Halves
of one id must agree on `name`, `description`, `fields`, `auth_steps` and every capability except
`environments`; a disagreement is `CONNECTOR_CONFIG` naming both modules and the attribute. Each row
gains:

```json
"halves": [
  {"environment": "SANDBOX", "side": "core",
   "module": "vector_trading.connectors.venues.okx.sandbox", "version": "1.0.0"},
  {"environment": "LIVE", "side": "external",
   "module": "the_installed_package.okx.live", "version": "1.4.0"}
]
```

The list is sorted by `environment` (`SANDBOX` before `LIVE`). `side` is `core` when the class's
module is under `vector_trading.connectors` (the fakes included), else `external`; the module path
decides, not how the class was loaded, so a test half loaded through `VT_CONNECTORS` is `external`.

`pbt connectors show <id>` prints one line per half with its environment, side, module and version.
`pbt connectors doctor` gains a `half` check: which module answered for the account's environment, and
whether it is the class `describe_all()` reports for that key. The additive field changes
`vt.connectors.list.v1`, `.show.v1` and `.doctor.v1` (C17); no existing key changes.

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
| `register(cls)` | Validates the class as today, then writes one key `(cls.id, env)` per entry of `cls.capabilities.environments`. The same class on a key it already owns is a no-op. A different class on any of those keys is `CONNECTOR_CONFIG` naming both modules, the key and the fix. |
| `discover()` | Built-ins, then entry points of group `vector_trading.connectors` sorted by name, then `VT_CONNECTORS`; returns `dict[tuple[str, Environment], type[Connector]]`. Idempotent. A broken entry point names its package, never `ImportError`. |
| `resolve(id, environment)` | The class on that key; a missing key raises `ConnectorEnvironmentUnavailable` (C16) when the id is known in another environment, and `ConnectorNotFound` listing the known ids when it is known nowhere. The returned class is guaranteed to advertise `environment` in `capabilities.environments`. |
| `get(id, config)` | `resolve(config.connector_id, config.environment)`, then build the instance. The no-config form is introspection only: it resolves `(id, SANDBOX)` when that key exists, else the id's only environment. |
| `describe_all()` | One row per id, sorted, with `halves` (section 2.2). |

Callers that change with the key:

| Caller | Change |
|---|---|
| `ConnectorService._connector_class` | Takes `(connector_id, environment)`; `_document`, `_view`, `_connector`, `_authenticated` and `add_account` pass `document.environment`. |
| `ConnectorService._connector` | Resolves with the document's environment, so a cached connector from the other environment is dropped first (as today) and cannot answer. |
| `vector_trading/cli/commands/connectors.py` | `_classes()` groups by id for `list`/`show`; an account command resolves `(id, document.environment)`. |
| `vector_trading/server/routes/connectors.py` | The same resolution for every account route; a route that builds a class from an id alone is removed. |

`get_account`, `accounts` and every read path keep working when only one half is installed: they use
the document's environment, so the error, when it comes, names the missing half rather than the id.

## 5. Errors and surfaces (C16)

| Class | `error.code` | Exit | API status | `details` |
|---|---|---|---|---|
| `ConnectorEnvironmentUnavailable` | `CONNECTOR_ENVIRONMENT_UNAVAILABLE` | 1 | 422 | `connector_id`, `environment`, `served` (sorted `list[str]`), `install` (distribution name or `null`) |

- The message says which half is missing, which environments the id serves and what to install when
  `install` is non-null: "connector 'binance' has no LIVE half; it serves SANDBOX. Install
  `<distribution>` for LIVE or add a SANDBOX account."
- The error is raised by `resolve`, by `get`, by `add_account` and by the `Connector` constructor. All
  four carry the same `details`; only the message's first clause differs ("no LIVE half" versus
  "class ... serves SANDBOX only"). An id with no half at all is `CONNECTOR_NOT_FOUND`, not this error.
- `served` is computed from the registry, except at the constructor fence, where it is the class's own
  `capabilities.environments`.
- `install` is a **data** lookup: `venues.KNOWN_HALVES[id][environment]`. The module that holds the
  table imports nothing from the distribution; with nothing installed, the hint still names it
  (section 11). The table's values are fixed in code, not in this spec, so this spec names no external
  package.
- The CLI and API report `error.code`, not the class name (Spec 33 section 6). `pbt connectors list`,
  `show` and `doctor` name the half that answered; a missing half is never rendered as an empty row.

## 6. Shared code boundary

Core layout:

```
vector_trading/connectors/venues/__init__.py   KNOWN_HALVES, SEALED, VenueBase
vector_trading/connectors/venues/binance/wire.py
vector_trading/connectors/venues/binance/base.py
vector_trading/connectors/venues/binance/sandbox.py
vector_trading/connectors/venues/binance/testing.py
vector_trading/connectors/venues/binance/fixtures/
```

`wire.py` is pure (no `httpx`, no clock, no disk) and is the **only** definition of `sign`, every
`parse_*`, `map_status`, `map_error` / `ERROR_TABLE`, the fills-cursor rule and the `HOSTS` / `MARKERS`
data. `base.py` holds `<V>Base(VenueBase)`: `connect`, `auth`, `refresh`, `instruments`,
`constraints`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`, `doctor` and
`request_headers`. It is never registered. `sandbox.py` holds `<V>Sandbox(<V>Base)`, which declares
`id`, `version`, `capabilities` (with `environments=(SANDBOX,)`) and `base_urls[SANDBOX]`. The external
package holds `<V>Live(<V>Base)` with `environments=(LIVE,)`.

The rule, in one sentence: **the mapping is written once in core; the half is written once per
environment and owns any behaviour that differs.**

| Layer | Rule | Proof |
|---|---|---|
| Sealed | `sign`, every `parse_*`, `map_status`, `map_error` / `ERROR_TABLE` and the fills-cursor rule may not be redefined by a half. | AST: each name is defined in exactly one module of the venue's import graph (behaviour 27). A half that redefines `sign` fails the suite hard; the guarantee is that check, not a subclass hook. |
| Inheritable and overridable | The flow — `connect`, `auth`, `refresh`, `instruments`, `constraints`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`, `doctor`, `request_headers` — is inherited by default and may be overridden by a half that differs. | The overridden class runs the full contract suite. A half that overrides `submit` must carry a test that exercises the override; a mutation in the override turns that test red. An override byte-identical to the base is a review flag, not a rule. |
| Hosts and markers | C14: a half does not narrow `hosts` or `sandbox_headers`. | `test_halves_do_not_narrow_hosts` compares each half with its base. |

`request_headers` is overridable, but C13 still applies: an override that drops a declared marker fails
behaviour 22, and a `LIVE` override that adds one fails 22c. The constructor's marker check is not a
substitute for the override's own test.

Rejected: **wire-only sharing with each half writing its own flow.** It duplicates D9 attribution, the
reconciliation calls and the host/marker plumbing per venue (about 40 KB per venue in the prototype)
and is exactly the divergence this epic forbids. The flow is inherited; a half overrides only where the
venue genuinely differs, and that override is a tested review item.

## 7. The template

`docs/venue-template/` is one source for both sides:

```
docs/venue-template/venue.toml      the one input: id, name, version, hosts, markers, base URLs,
                                    capabilities, wire path, mode
docs/venue-template/wire.py.tmpl
docs/venue-template/base.py.tmpl
docs/venue-template/half.py.tmpl
docs/venue-template/testing.py.tmpl
docs/venue-template/NOTES.md.tmpl
docs/venue-template/REQUIREMENTS.md
scripts/render_venue_template.py    --mode sandbox|live|both --venue <id> --out DIR
```

| Mode | Ships in | Renders | Declares |
|---|---|---|---|
| `sandbox` | core | `wire.py`, `base.py`, `sandbox.py`, `testing.py`, a `ContractCase` | `environments=(SANDBOX,)`, both host tables (live may be empty only when the sandbox host is distinct), `sandbox_headers`, `base_urls[SANDBOX]`, capabilities, the wire path |
| `live` | external | one self-contained `client.py` importing only the public `vector_trading.connectors` API | `environments=(LIVE,)`, `hosts[LIVE]`, `base_urls[LIVE]`, empty `sandbox_headers`; the SSI shape |
| `both` | both | wire, base and sandbox half in core; live half in the external package | all of the above from one `venue.toml` |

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
   sandbox half passes `ConnectorContract`; `pbt connectors add binance:a --env live` raises the named
   error with zero network.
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
grep -rn --exclude='test_*.py' "testnet\|openapi-uat\|x-simulated-trading\|hmac" <the external package>/{binance,okx,dnse}
```

is empty. The grep leaves out test modules: their independent HMAC vectors check core's signing and
stay. A second reviewer check: `pbt connectors show binance` prints a core SANDBOX line and an
external LIVE line from the installed packages, at one `CONTRACT_REVISION`.

CNX-02a/02b and CNX-03 own disjoint files: CNX-02a/02b own `venues/**`, `registry.py` and
`contract.py`; CNX-03 owns `docs/venue-template/**`, `scripts/render_venue_template.py`,
`docs/ADD_A_CONNECTOR.md` and `tests/python/test_venue_template.py`.

## 10. Contract suite additions (C19)

The suite asserts two more behaviours. Its other 26 are unchanged.

27. **Single source of the mapping.** For the connector under test, `sign`, every `parse_*`,
    `map_status`, `map_error` / `ERROR_TABLE` and the fills-cursor rule are each defined in exactly one
    module of the class's import graph; a second definition — in a subclass, a sibling module or a half
    — fails the probe. `contract.assert_single_source(cls)` runs the same check for an external
    package's own suite, so the external live half cannot quietly define a parser. The AST scan covers
    `vector_trading/connectors/venues/**` and every installed half module; a half that redefines a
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
| `tests/python/test_venue_halves.py::test_one_copy_of_each_mapping` | Behaviour 27's AST scan over `venues/**` and installed halves. |
| `::test_half_overriding_a_sealed_name_fails` | A deliberately wrong half that redefines `sign` is red on 27. |
| `::test_half_override_is_the_one_that_runs` | A fixture half overrides `submit` with an observable marker; the suite passes and the marker proves the override ran. |
| `::test_halves_do_not_narrow_hosts` | C14: every half's `hosts` and `sandbox_headers` equal its base's. |
| `::test_known_halves_is_data` | With nothing installed (the distribution is not importable in the test environment), the missing half's `details.install` still names it, and no external module was imported. |
| `tests/python/test_venue_template.py` | Section 7's mutation matrix and the clean-render case. |
| `tests/python/test_connector_registry.py` | The key, the overlap error, `resolve`, the `halves` field, the revision gates. |
| `tests/python/test_connector_contract.py` | Behaviours 27 and 28 for every registered connector. |

| CCR | Change | Where |
|---|---|---|
| CCR-34-1 | The Python carve-out widens from the connector contract to `vector_trading/connectors/venues/`: wire mapping only, no risk, accounting or market rule. | [Spec 19](19_CODING_RULES.md) section 3 |
| CCR-34-2 | Sandbox halves are Python in core under `connectors/venues/`; the live half is an external package; the alpha-host seam keeps the same boundaries. | [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 |
| D3 replaced | Spec 33's "no venue in core" becomes D13; section 1, the error table, the registry, the suite count and the checklist follow. | [Spec 33](33_LIVE_CONNECTORS.md) sections 1, 2, 6, 7, 9, 10, 13 |

Checklist:

- [ ] `resolve(id, env)` never returns a class that does not advertise `env`; two classes on one key
  fail `discover()` naming both modules and the key.
- [ ] With no venue installed, `describe_all()` ids are exactly `fake`, `fake-otp` and `fake-shared`;
  each row carries two `halves` entries (`SANDBOX` and `LIVE`), both `side: "core"`.
- [ ] `pbt connectors add binance:a --env live` with only core installed raises
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE`, sends nothing and sets `details.install` to the distribution.
- [ ] `grep -rn "def sign" vector_trading/connectors/venues/` finds one definition per venue.
- [ ] A half that redefines `sign` fails behaviour 27; a half that overrides `submit` passes all 28 and
  its override is exercised by a test.
- [ ] Every template requirement is mutation-tested; a deleted tag turns its named behaviour red.
- [ ] The review quotes each venue's host table from its documentation; a shared host with no marker
  (the OKX failure) is a blocking finding, because no local check can see a false empty `hosts[LIVE]`.
- [ ] The external package declares `contract_revision = 2`; core accepts it, and a class above
  `CONTRACT_REVISION` is `CONNECTOR_CONFIG` naming the package.
- [ ] `make check` stays network-free.

# Template requirements

Every rule-carrying line of the templates carries `# REQ:<name>`. `tests/python/test_venue_template.py`
renders each mode, deletes one tagged line at a time, and requires the generated contract run to go
red **on the behaviour that names the requirement**. A tag whose deletion stays green is an
"untested requirement" and fails the suite.

| Tag | Where | Requirement | Red on |
|---|---|---|---|
| `REQ:hosts-live` | `wire.py.tmpl` | C14: the host table names every host the venue has, keyed by environment, even when a half serves one environment. | behaviour 22 (`assert cls.hosts.get(Environment.LIVE)`) |
| `REQ:markers` | `wire.py.tmpl` | C13: a sandbox on a shared host declares the exact marker headers; an empty dict is legal only for a distinct sandbox host. | behaviour 22b (the constructor refuses a shared host with no marker) |
| `REQ:request-headers` | `base.py.tmpl` | Every request is built through `request_headers()`, so no endpoint can forget the sandbox markers. | behaviour 22b (a request without the declared marker) |
| `REQ:host-fence` | `base.py.tmpl` | Spec 34 12.5 rule 2: a sandbox connector refuses a request to any host that is not its sandbox host, before a socket opens. | the generated `test_a_request_outside_the_sandbox_hosts_is_never_sent` |
| `REQ:environment` | `half.py.tmpl` | A half declares exactly one environment; the registry keys it by `(id, environment)`. | behaviour 28 (the environment fence) |
| `REQ:contract-revision` | `half.py.tmpl` | The half declares the contract revision it was written against; the registry refuses an old or newer package by that integer. | the generated registry-gate case (`test_registry_gate_contract_revision`) |
| `REQ:sealed-sign` | `wire.py.tmpl` | `sign` is defined once, in `wire.py`; neither a half nor a sibling module redefines it. | behaviour 27 (the mapping is defined once) |

## Rules the template cannot mutation-test

These are real rules (Spec 34 sections 3, 6 and 7) but deleting one line cannot make the generated
suite red, so they are review items instead of tags:

- **A false empty `hosts.LIVE`** for a shared host is a lie no local check can see. The renderer
  refuses the known case (shared host with no marker, `both` with no LIVE host), but only a review
  that quotes the venue's documentation catches a wrong value.
- **The mapping is the venue's own**: `sign`, the parsers, the status and error tables are copied
  from the venue's documentation. A parser that is wrong in the same way as a wrong fixture stays
  green; the fixture must be taken from documentation, not from the implementation.
- **An override of the flow** (a half that differs) has to be exercised by that half's own test.
  The template has no override, so there is no line to delete; a real venue's review asks for the
  test that turns red when the override's body is mutated.
- **The two plugins of a venue carry the same `_<venue>/` folder**: each defines the mapping once,
  and behaviour 27 checks each. That the two copies are equal is a check of the repository that holds
  both; a template line cannot express it.

# Vector Trading Harness Documentation

| Directory | Audience | Content |
|---|---|---|
| [`MIGRATING_TO_VTH.md`](MIGRATING_TO_VTH.md) | Existing users, after the rename | What to change for the new names: the `vth` command, links, bots, the terminal UI and desktop app, Docker Compose and repository URLs |
| [`server_access.md`](server_access.md) | Users and operators of `vth serve` | Who can reach the server, how to allow a host name or an origin, proxies, refused reads of `/api/`, the stated gaps, and upgrading older installs |
| [`distributed_mode.md`](distributed_mode.md) | Operators of a main with compute workers, laptops or the desktop app | Add a worker, run a job on it with `--on`, pair a laptop or the desktop app, recover a lost worker, remove one |
| [`live_export.md`](live_export.md) | Users who connect other apps or AI clients to `vth serve` | Export keys, the live stream for web pages and scripts, MCP, another machine, revoking and usage, and every field that leaves the app |
| [`database.md`](database.md) | UI and backend developers | The snapshot database schema, how to apply it, and the synthetic smoke data |
| [`cli/`](cli/README.md) | Developers and AI agents who **implement** or **drive** the `vth` command line | Every command, flag, input, output (text and JSON), exit code, schema and build rule |
| [`ADD_A_CONNECTOR.md`](ADD_A_CONNECTOR.md) | Developers adding a venue | The three venue modes, the renderer command, what a half may override, and the review checklist |
| [`venue-template/`](venue-template/REQUIREMENTS.md) | Developers adding a venue | The one-input template, its requirement tags and the mutation matrix that proves them |
| [`extending/`](extending/data-source.md) | Developers who extend vth | "Your first ..." in ten steps: a [data source](extending/data-source.md), an [execution algorithm](extending/execution-algo.md), a [broker](extending/broker.md) and a [JS plugin](extending/js-plugin.md), each from a template folder of a community repository; and [a chat harness as a plugin](extending/harness.md), the program of a coding agent in the chat, and [an execution profile](extending/execution-profile.md), one file of rules for how an order is worked |
| [`releasing.md`](releasing.md) | The release owner and developers who change dependencies or release keys | The owner's offline signing key, signing and publishing a draft release, keeping the dependency lock with `make lock`, and key rotation, loss and compromise |

The authoritative design lives in [`../specs/`](../specs/00_INDEX.md). The documents here restate the
CLI parts of the specs in a form that can be implemented command by command, and they add worked
input and output examples. When a document here and a spec disagree, the spec is right and the
document has a bug ([`cli/10_open_points.md`](cli/10_open_points.md) lists the known cases).

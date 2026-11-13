# VectorTrading Documentation

| Directory | Audience | Content |
|---|---|---|
| [`database.md`](database.md) | UI and backend developers | The snapshot database schema, how to apply it, and the synthetic smoke data |
| [`cli/`](cli/README.md) | Developers and AI agents who **implement** or **drive** the `pbt` command line | Every command, flag, input, output (Markdown and JSON), exit code, schema and build rule |

The authoritative design lives in [`../specs/`](../specs/00_INDEX.md). The documents here restate the
CLI parts of the specs in a form that can be implemented command by command, and they add worked
input and output examples. When a document here and a spec disagree, the spec is right and the
document has a bug ([`cli/10_open_points.md`](cli/10_open_points.md) lists the known cases).

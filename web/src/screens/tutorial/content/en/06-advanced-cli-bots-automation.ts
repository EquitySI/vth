import type { TutorialLesson } from "../types";

export const lesson06AdvancedCliBotsAutomation: TutorialLesson = {
  id: "06-advanced-cli-bots-automation",
  order: 6,
  title: "Automation and advanced operations: CLI scripting, bots, custom execution and venue integration",
  summary:
    "Run the platform like an organization: script it with JSON schemas, manage a force of bots and schedules, talk to many models in the Agent Chat, write your own ExecutionAlgo and add a new exchange with the venue template.",
  level: "advanced",
  topic: "platform",
  readMinutes: 22,
  keyTerms: [
    "vth",
    "JSON schema",
    "Bots",
    "Schedules",
    "Agent Chat",
    "Father",
    "Chief of staff",
    "ExecutionAlgo",
    "vth-exec-contrib",
    "client_order_id",
    "idempotency",
    "venue-template",
    "rebalance",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Production-grade automation with the vth JSON schemas",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness follows the principle 'The CLI is the one interface'. Every vth command accepts the --json flag and prints its result in a standard envelope format with a versioned schema name for each command, for example vt.backtest.v1, vt.optimize.v1, vt.check.v1, vt.runs.list.v1, vt.bots.schedules.add.v1, vt.exec.run.v1, and vt.error.v1 when something fails. DevOps and quant engineers can then write bash or Python scripts that plug into automated CI/CD systems.",
    },
    {
      kind: "code",
      language: "json",
      title: "The standard JSON envelope that vth --json returns",
      code: `{
  "ok": true,
  "schema": "vt.backtest.v1",
  "data": {
    "run_id": "r_8a9f1830",
    "alpha": "sample_momentum",
    "profile": "binance_spot",
    "metrics": {
      "sharpe_ratio": 1.842,
      "sortino_ratio": 2.415,
      "max_drawdown": -0.142,
      "cagr": 0.384,
      "win_rate": 0.542,
      "profit_factor": 1.954
    }
  }
}`,
    },
    {
      kind: "code",
      language: "bash",
      title: "An example that pulls out metrics with jq in a shell script",
      code: `#!/usr/bin/env bash
set -euo pipefail

# Run a backtest with --json at the end and pull out the Sharpe ratio and the Max Drawdown (a negative number) with jq
RESULT=$(vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot --json)

SHARPE=$(echo "$RESULT" | jq -r '.data.metrics.sharpe_ratio')
MAX_DD=$(echo "$RESULT" | jq -r '.data.metrics.max_drawdown')

echo "Strategy check: Sharpe = $SHARPE, Max Drawdown = $MAX_DD"

# A rule-of-thumb quality gate (heuristic)
if (( $(echo "$SHARPE > 1.5" | bc -l) )) && (( $(echo "$MAX_DD > -0.20" | bc -l) )); then
  echo "The strategy passes the reference gate. It may move on to Paper Trading!"
else
  echo "The strategy does not pass the reference gate!" >&2
  exit 1
fi`,
    },
    {
      kind: "heading",
      text: "2. Agents, departments and schedules",
    },
    {
      kind: "paragraph",
      text: "To run a quant fund or a large portfolio with dozens of strategies working all the time, Vector Trading Harness has an organization model for its bots:",
    },
    {
      kind: "bullets",
      items: [
        "Chief of staff (Father): a special bot with the fixed id father, with the highest authority over the whole system. The chief of staff can create and edit departments, assign work and manage the permissions of the bots below it.",
        "Departments: groups of bots by area of work (for example Quant Research, Risk Management, Execution Operations). A Department Head manages the bots inside the department.",
        "Isolated workspaces: each bot has its own folder at $VT_HOME/bots/<bot_id>/ with the files AGENT.md (behaviour instructions), bot.json, skills/ (tool skills), memory/ (long-term memory) and files/ (working files), and the schedules are at $VT_HOME/bots/.schedules/ (managed in the app at /agents and /agents/:id; the schedules of every agent are at /schedules and their runs at /schedules/runs).",
        "Multi-model Agent Chat: talk straight to the leading large language models through harnesses made for them, such as agy, claude, codex, omp, opencode, grok, qwen and devin (in the app at /chat).",
        "Schedules: automatic scheduling that starts a chat turn or a task with nobody at the controls (a non-interactive chat turn) from a cron expression or a repeating cycle.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Managing bots and schedules from the CLI",
      code: `# List the bots that are running in the system
vth bots list

# Create a department and a new bot (an id uses only lower-case letters, digits and hyphens)
vth departments create quant-research --name "Quant Research"
vth bots create momentum-specialist --name "Momentum Specialist" --department quant-research

# Save a prompt in the bot's files/ and attach a schedule with --prompt-file (or pass '-' to read stdin)
vth bots files write momentum-specialist prompts/daily-rebalance.md - < prompt.md
vth bots schedules add momentum-specialist daily-rebalance \\
  --cron "0 8 * * 1-5" \\
  --prompt-file prompts/daily-rebalance.md

# Or read the prompt straight from stdin with the '-' argument
vth bots schedules add momentum-specialist daily-rebalance - \\
  --cron "0 8 * * 1-5" <<< "Check the new data, work out the alpha weights and rebalance the portfolio"

# See the history of the runs of a bot's schedules
vth bots schedules runs momentum-specialist`,
    },
    {
      kind: "heading",
      text: "3. Writing your own execution algorithm (the ExecutionAlgo protocol)",
    },
    {
      kind: "paragraph",
      text: "Besides the two built-in execution algorithms (market and limit) and the plugins equitysi/twap, equitysi/vwap and equitysi/best-bid-ask, Vector Trading Harness lets a developer write private order-splitting algorithms (such as Iceberg, Sniper or Percent-of-Volume, POV) through the ExecutionAlgo protocol:",
    },
    {
      kind: "code",
      language: "python",
      title: "The standard skeleton of a custom ExecutionAlgo",
      code: `from decimal import Decimal
from typing import Mapping

from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    ExecutionAlgo,
    Finish,
    HistoryPlanner,
    ParentOrder,
    ParentState,
    Send,
    Slice,
    Snapshot,
    Wait,
)


class CustomIcebergAlgo:
    """A custom Iceberg algorithm: show only a small part of the size on the order book."""

    name: str = "custom-iceberg"
    version: str = "1.0.0"
    contract_revision: int = EXEC_CONTRACT_REVISION
    options_schema: Mapping[str, str] = {
        "display_qty": "decimal",
        "variance_pct": "decimal",
    }
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        # Check the price step, the size step and the other valid constraints
        if parent.qty <= Decimal("0"):
            raise ValueError("The size of the parent order must be greater than 0")

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        # Plan how to split the parent order into child slices (a pure function)
        # The sizes of all the slices must add up exactly to parent.qty
        slices: list[Slice] = []
        # The logic that works out the Slice objects goes here...
        return tuple(slices)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        # A pure function: use state.remaining_qty, state.next_index and state.children
        parent = state.parent
        if state.remaining_qty <= Decimal("0"):
            return Finish(reason="plan-complete")
        if snapshot.at >= parent.period.end:
            return Finish(reason="window-end")
        # Build the next Child from state.next_index and return Send(child=...)
        child = Child(
            index=state.next_index,
            qty=min(state.remaining_qty, Decimal(parent.options.get("display_qty", state.remaining_qty))),
            price=parent.limit_price,
            order_type=OrderType.LIMIT if parent.limit_price is not None else OrderType.MARKET,
            tif=TimeInForce.GTC if parent.limit_price is not None else TimeInForce.IOC,
        )
        return Send(child=child)`,
    },
    {
      kind: "callout",
      tone: "info",
      title: "The purity rule and a deterministic client_order_id",
      text: "The functions validate, plan and decide must be pure functions: no network calls, no reading of the system clock (datetime.now) and no random numbers without a seed. The client_order_id of each slice must be made fully deterministically from the parent order, so that it is idempotent: if the connection drops and the order is sent again, the exchange refuses to create a duplicate.",
    },
    {
      kind: "paragraph",
      text: "To register a new algorithm in the system, declare the vector_trading.execution entry point in the pyproject.toml of the extension package.",
    },
    {
      kind: "heading",
      text: "4. Adding a new exchange with the venue template",
    },
    {
      kind: "paragraph",
      text: "When you need to connect an exchange or a broker that is not in the supported list yet, use the ready-made skeleton in docs/venue-template/:",
    },
    {
      kind: "table",
      headers: ["Template file", "What it is responsible for and what you write"],
      rows: [
        ["venue.toml", "Declares id, name, version, description, environments, [hosts], [base_urls], [markers], [capabilities] (including supports_quote) and [wire]."],
        ["wire.py.tmpl", "The sealed mapping part: HOSTS, MARKERS, sign, the parse_* functions, map_status, map_error / ERROR_TABLE and fills_cursor."],
        ["base.py.tmpl", "The shared flow class that extends VenueBase: connect, close, auth, instruments, constraints, account, submit, cancel, open_orders, fills_since, doctor (using request_headers())."],
        ["half.py.tmpl", "Declares the half class for each environment (SANDBOX or LIVE): id, version, contract_revision, fields, auth_steps, capabilities (including supports_quote) and base_urls."],
        ["testing.py.tmpl", "The contract test suite: Mock (httpx.MockTransport), ContractCase(ConnectorContract) and test_registry_gate_contract_revision."],
        ["NOTES.md.tmpl", "A generated checklist (NOTES.md) for each render mode (sandbox, live, both) that lists the # FILL: items and the rules that must not be broken."],
        ["REQUIREMENTS.md", "The specification of the # REQ:{name} tags, which are mutation-tested by tests/python/test_venue_template.py."],
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Check the quality of a connector before you release it",
      text: "Run vth connectors doctor {venue}:{account} on the Sandbox environment to confirm that every network ping, API permission check, balance reconciliation and simulated order submit and cancel passes before the connector goes into operation.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "JSON schema",
          meaning: "A strict, versioned contract that defines the shape of the JSON data of the CLI commands.",
        },
        {
          term: "Bots",
          meaning: "Agents with their own workspace, memory, skills and working context.",
        },
        {
          term: "Chief of staff",
          meaning: "The highest title of administration, held by the bot 'father', with the power to control and assign work in the whole system.",
        },
        {
          term: "Schedules",
          meaning: "Automation schedules that start conversation turns or regular tasks from cron.",
        },
        {
          term: "ExecutionAlgo",
          meaning: "A pure Python protocol that defines the logic for splitting and steering a parent order into child orders.",
        },
        {
          term: "idempotency",
          meaning: "The property that sending an order request many times still produces exactly one result on the exchange.",
        },
        {
          term: "client_order_id",
          meaning: "A unique order id made by the client itself, used to prevent duplicate orders and to reconcile with the exchange.",
        },
        {
          term: "venue-template",
          meaning: "A standard skeleton that lets a developer build a connector to a new exchange quickly.",
        },
        {
          term: "rebalance",
          meaning: "Rebalancing the portfolio: adjusting the held amounts of the assets back to the target weights.",
        },
      ],
    },
  ],
};

import { useRef, useState } from "react";
import { errorText } from "../../api/cli";
import { strategiesMethodCheck, type MethodCheck, type MethodProblem } from "../../api/strategies";
import { Badge, Button, Card, KeyValue, Notice, Screen, Stack, Table, Text, TextArea } from "../../design/primitives";
import { plural } from "../shared/format";

// A combine method written as code, checked by `strategies method-check -`. Check only: the source goes to that one command
// on stdin, which reads it and never runs it, and the page never runs it either. It is not saved, and a fit cannot use it:
// running a code method needs a sandbox that does not exist yet. The page says so plainly.

export const METHOD_PATH = "/research/strategies/method";

/** Problems listed before "Show more". */
export const PROBLEM_PAGE = 10;

/** The source the editor opens with: a method that passes the check. */
export const TEMPLATE = `from vector_trading import register_method


@register_method(name="equal_floor", description="Equal weights with a floor per member.")
def method(returns, previous, floor: float = 0.02):
    members = list(returns.columns)
    weight = max(1.0 / len(members), floor)
    total = weight * len(members)
    return {name: weight / total for name in members}
`;

/** Why Save is off: always, for now. */
export const SAVE_OFF = "A code method cannot be saved yet: it would have to run, and there is no sandbox to run it in.";
export const CHECK_ONLY = "Check only: the code is read by the check and never run, here or on the PC. It has no weights and no results.";

export type CheckState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "done"; check: MethodCheck; source: string }
  | { status: "failed"; message: string };

const KIND = { error: "Error", warning: "Warning" } as const;

function Problems({ problems }: { problems: MethodProblem[] }) {
  const [shown, setShown] = useState(PROBLEM_PAGE);
  const rows = problems.slice(0, shown);
  return (
    <Stack gap={2}>
      <Table
        label="Problems"
        dense
        rows={rows}
        rowKey={(row: MethodProblem) => `${row.line}:${row.column}:${row.code}`}
        columns={[
          { key: "line", header: "Line", keep: true, cell: (row: MethodProblem) => <Text variant="number">{`${row.line}:${row.column}`}</Text> },
          { key: "kind", header: "Kind", cell: (row) => <Badge label={KIND[row.severity]} tone={row.severity === "error" ? "danger" : "warning"} /> },
          { key: "rule", header: "Rule", cell: (row) => <Text variant="mono" size="sm">{row.code}</Text> },
          { key: "message", header: "Message", primary: true, cell: (row) => <Text size="sm">{row.message}</Text> },
          { key: "fix", header: "Fix", cell: (row) => <Text size="sm" tone="muted">{row.fix}</Text> },
        ]}
      />
      {problems.length > shown ? (
        <Stack direction="row" gap={2} align="center" wrap>
          <Text size="sm" tone="muted">{`Showing ${rows.length} of ${problems.length} problems`}</Text>
          <Button label="Show more" variant="secondary" size="sm" onPress={() => setShown((count) => count + PROBLEM_PAGE)} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function Outcome({ state, stale, onRetry }: { state: CheckState; stale: boolean; onRetry: () => void }) {
  if (state.status === "idle") {
    return <Text tone="muted">Not checked yet. Check reads the code and lists what is wrong with it.</Text>;
  }
  if (state.status === "checking") {
    return <Text announce>Checking the code...</Text>;
  }
  if (state.status === "failed") {
    return (
      <Notice tone="danger" title="The check did not finish" action={{ label: "Try again", onPress: onRetry }}>
        {state.message}
      </Notice>
    );
  }
  const { check } = state;
  const errors = check.problems.filter((problem) => problem.severity === "error").length;
  return (
    <Stack gap={3}>
      {stale ? (
        <Notice tone="warning" title="The code changed after the check" action={{ label: "Check again", onPress: onRetry }}>
          What is listed below is of the code as it was.
        </Notice>
      ) : null}
      {check.ok ? (
        <Notice tone="success" title="The check passed">
          {check.hash ? `Its hash is ${check.hash}. It was not run: there are no weights to show.` : "It was not run: there are no weights to show."}
        </Notice>
      ) : (
        <Notice tone="danger" title={`The check found ${plural(errors, "error")}`}>
          Fix each one and check again. Nothing was run.
        </Notice>
      )}
      {check.problems.length > 0 ? <Problems key={check.problems.length} problems={check.problems} /> : null}
      {check.params.length > 0 ? (
        <KeyValue
          items={check.params.map((param) => ({ label: param.name, value: `${param.type}, default ${String(param.default)}`, mono: true }))}
        />
      ) : null}
    </Stack>
  );
}

export interface CodeMethodProps {
  onBack: () => void;
  check?: typeof strategiesMethodCheck | undefined;
}

export function CodeMethod({ onBack, check = strategiesMethodCheck }: CodeMethodProps) {
  const [source, setSource] = useState(TEMPLATE);
  const [state, setState] = useState<CheckState>({ status: "idle" });
  // A second press while a check is on its way sends nothing.
  const checking = useRef(false);
  const run = () => {
    if (checking.current || source.trim() === "") {
      return;
    }
    checking.current = true;
    const sent = source;
    setState({ status: "checking" });
    check(sent).then(
      (answer) => setState({ status: "done", check: answer, source: sent }),
      (error: unknown) => setState({ status: "failed", message: errorText(error) }),
    ).finally(() => {
      checking.current = false;
    });
  };
  const stale = state.status === "done" && state.source !== source;
  return (
    <Screen title="Code method" subtitle="Check only" back={{ label: "New strategy", onPress: onBack }}>
      <Stack gap={4}>
        <Notice tone="info" title="It never runs">{CHECK_ONLY}</Notice>
        <Card
          title="Editor"
          actions={
            <Stack direction="row" gap={2} align="center" wrap>
              <Button label={state.status === "checking" ? "Checking..." : "Check"} busy={state.status === "checking"} disabled={source.trim() === "" || state.status === "checking"} onPress={run} />
              <Button label="Save" variant="secondary" disabled onPress={() => undefined} />
            </Stack>
          }
        >
          <Stack gap={2}>
            <TextArea label="Method source" mono rows={14} value={source} onChange={setSource} hint="Python: a function method(returns, previous, ...) under @register_method." />
            <Text size="sm" tone="muted">{SAVE_OFF}</Text>
          </Stack>
        </Card>
        <Card title="Outcome">
          <Outcome state={state} stale={stale} onRetry={run} />
        </Card>
      </Stack>
    </Screen>
  );
}

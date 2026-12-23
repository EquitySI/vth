import type { Problem, ValidateResult } from "../../design/contract/alphas";
import {
  Badge,
  Button,
  CodeView,
  KeyValue,
  Notice,
  Segmented,
  Skeleton,
  Stack,
  Steps,
  Table,
  Text,
  Toolbar,
  type Column,
  type StepItem,
} from "../../design/primitives";
import { ErrorText } from "../alphas/parts";
import { CHECK_TABS, PROBLEM_PAGE, checkOf, errorCount, marksOf, visibleProblems, warningCount } from "../alpha-studio/studioModel";
import { formatCount, plural } from "../shared/format";
import type { CodeModel } from "./useCode";

// The Code tab: the file of the alpha with the marks of Lint in its gutter, its toolbar, and under it one switch between
// Problems, Validate and Output. The code is read only: the file is edited in the person's own editor and this page reads
// it again, so what is shown is always the saved file and Save has nothing to write.

/** As many lines as a 1440 x 900 window holds with the checks still in sight under them. */
const CODE_LINES = 26;

export interface CodeTabProps {
  name: string;
  code: CodeModel;
  /** The lines of the backtest Run started on this page. */
  output: readonly string[];
  /** How far it is; null when none is going. */
  percent: number | null;
}

export function CodeTab(props: CodeTabProps) {
  const { name, code, output, percent } = props;
  const { local } = code;
  const { state } = code.file;
  if (state.data === null) {
    return state.status === "error" ? (
      <Notice tone="danger" title="The code did not load" action={{ label: "Try again", onPress: code.file.retry }}>
        <ErrorText error={state.error} />
      </Notice>
    ) : (
      <Skeleton label="Loading the code" shape="code" slow={state.slow} />
    );
  }
  const check = checkOf(local);
  return (
    <Stack gap={3}>
      {local.failed ? (
        <Notice tone="danger" title={local.failed.what === "lint" ? "Lint did not finish" : "Validate did not finish"} action={{ label: "Dismiss", onPress: code.onClearFailed, variant: "secondary" }}>
          <ErrorText error={local.failed.error} />
        </Notice>
      ) : null}
      <Toolbar
        label="Code actions"
        start={
          <>
            <Button label="Save" icon="file" variant="secondary" size="sm" disabled onPress={() => undefined} />
            <Badge label="Saved" tone="success" dot />
          </>
        }
        end={
          <>
            <Button label="Lint" icon="search" variant="secondary" size="sm" busy={local.busy.lint} onPress={code.onLint} />
            <Button label="Validate" icon="shield" variant="secondary" size="sm" busy={local.busy.validate} onPress={code.onValidate} />
          </>
        }
      />
      <CodeView label={`Code of ${name}`} code={state.data} marks={marksOf(local.problems)} visibleLines={CODE_LINES} {...(local.chosenLine === null ? {} : { chosenLine: local.chosenLine })} />
      <Stack gap={2}>
        <Segmented
          label="Checks"
          size="sm"
          value={check}
          onChange={(value) => code.onCheck(CHECK_TABS.find((tab) => tab === value) ?? "problems")}
          options={[
            { value: "problems", label: local.problems.length > 0 ? `Problems ${local.problems.length}` : "Problems" },
            { value: "validate", label: "Validate" },
            { value: "output", label: "Output" },
          ]}
        />
        {check === "problems" ? <Problems {...props} /> : check === "validate" ? <Validate result={local.validate} busy={local.busy.validate} /> : <Output output={output} percent={percent} />}
      </Stack>
    </Stack>
  );
}

function Problems({ code }: CodeTabProps) {
  const { local } = code;
  const all = local.problems;
  if (all.length === 0) {
    return <Text tone="muted">No problems in this version of the file. Lint found no banned import or call and no unused value.</Text>;
  }
  const { rows, total } = visibleProblems(all, local.problemPages);
  const errors = errorCount(all);
  const warnings = warningCount(all);
  const columns: Column<Problem>[] = [
    { key: "line", header: "Line", primary: true, cell: (problem) => <Text variant="mono" weight="medium" nowrap>{`${problem.line}:${problem.column}`}</Text> },
    {
      key: "severity",
      header: "Kind",
      cell: (problem) => <Badge label={problem.severity === "error" ? "Error" : "Warning"} tone={problem.severity === "error" ? "danger" : "warning"} icon="alert" />,
    },
    { key: "message", header: "Message", cell: (problem) => <Text>{problem.message}</Text> },
    { key: "code", header: "Rule", optional: true, cell: (problem) => <Text variant="mono" size="sm" tone="muted">{problem.code ?? "-"}</Text> },
  ];
  const remaining = total - rows.length;
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        {`${errors > 0 ? plural(errors, "error") : "No errors"} and ${warnings > 0 ? plural(warnings, "warning") : "no warnings"}.${errors > 0 ? " An error blocks Run." : ""}`}
      </Text>
      <Table
        label="Problems"
        columns={columns}
        rows={rows}
        rowKey={(problem) => `${problem.line}:${problem.column}:${problem.code ?? ""}:${problem.message}`}
        onOpen={(problem) => code.onChooseLine(problem.line)}
        openLabel={(problem) => `Show line ${problem.line} in the code`}
        dense
      />
      {remaining > 0 ? (
        <Stack gap={2}>
          <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.length)} of ${plural(total, "problem")}`}</Text>
          <Button label={`Show ${formatCount(Math.min(PROBLEM_PAGE, remaining))} more`} variant="secondary" fill onPress={code.onMoreProblems} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function Validate({ result, busy }: { result: ValidateResult | null; busy: boolean }) {
  if (busy && result === null) {
    return <Skeleton label="Validating the alpha" shape="rows" rows={4} />;
  }
  if (result === null) {
    return <Text tone="muted">Validate checks the imports, the signature, the output, a look-ahead and the lookback. Press Validate to run it on this version of the file.</Text>;
  }
  const steps: StepItem[] = result.steps.map((step) => ({
    id: step.id,
    label: step.label,
    state: step.state,
    ...(step.state === "failed" && step.message ? { error: step.message } : {}),
  }));
  const measured = [
    result.prefix_bars_tested === null ? null : { label: "Bars tested for look-ahead", value: formatCount(result.prefix_bars_tested) },
    result.prefix_mismatches === null ? null : { label: "Bars that differ", value: formatCount(result.prefix_mismatches) },
    result.lookback_declared === null ? null : { label: "Lookback declared", value: `${formatCount(result.lookback_declared)}\u00A0bars` },
    result.lookback_measured === null ? null : { label: "Lookback measured", value: `${formatCount(result.lookback_measured)}\u00A0bars` },
    result.rows_checked === null ? null : { label: "Rows checked", value: formatCount(result.rows_checked) },
  ].filter((item) => item !== null);
  return (
    <Stack gap={3}>
      <Notice tone={result.ok ? "success" : "danger"} title={result.ok ? "Validation passed" : "Validation failed"}>
        {result.message}
      </Notice>
      <Steps label="Validation checks" steps={steps} />
      {measured.length > 0 ? <KeyValue items={measured} /> : null}
    </Stack>
  );
}

function Output({ output, percent }: { output: readonly string[]; percent: number | null }) {
  if (output.length === 0) {
    return <Text tone="muted">Nothing yet. The lines of a backtest appear here as it runs.</Text>;
  }
  return (
    <Stack gap={2}>
      <CodeView label="Output of the backtest" code={output.join("\n")} visibleLines={10} plain />
      {percent === null ? null : <Text size="sm" tone="muted" announce>{`Running, ${Math.round(percent)} % done.`}</Text>}
    </Stack>
  );
}

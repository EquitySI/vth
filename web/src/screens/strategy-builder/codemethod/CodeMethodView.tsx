import type { ScreenState } from "../../../design/contract/common";
import type { MethodCheck, MethodProblem } from "../../../api/strategies";
import {
  BareField,
  Badge,
  Button,
  CodeView,
  Disclosure,
  Notice,
  Select,
  SettingList,
  SettingRow,
  Skeleton,
  Stack,
  Table,
  Tabs,
  Text,
  TextArea,
  type Column,
  type Option,
} from "../../../design/primitives";
import { formatCount, plural } from "../../shared/format";
import type { CodeTemplate } from "./client";
import {
  BLOCKED_BADGE,
  CHECK_ONLY,
  CODE_TABS,
  NEVER_RUN,
  PROBLEM_PAGE,
  defaultText,
  errorCount,
  isChecking,
  isStale,
  marksOf,
  pinnedHash,
  saveReason,
  visibleProblems,
  warningCount,
  type CodeModel,
  type CodeTab,
} from "./model";

// The code method of the Combine step, check only (D-124): a template to start from, the code, the parameters read from
// its signature, what the sample check is, and the problems of the last check. It has no run, no saved version and no
// assignment: the check reads the code and never runs it.

/** The lines of the editor before it scrolls. */
const CODE_LINES = 18;

/** The imports a method may use, as the check allows them. */
export const ALLOWED_IMPORTS = ["vector_trading", "math", "typing", "__future__"] as const;

type Param = MethodCheck["params"][number];

export interface CodeMethodViewProps {
  templates: ScreenState<CodeTemplate[]>;
  model: CodeModel;
  onTemplate: (id: string) => void;
  onTab: (tab: CodeTab) => void;
  onSource: (source: string) => void;
  onCheck: () => unknown;
  onLine: (line: number) => void;
  onMore: () => void;
  onRetryTemplates: () => void;
}

/** The badges and the sentence over every other part: what this is, and what it is not. */
export function Warnings() {
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge label={NEVER_RUN} tone="info" icon="shield" />
        <Badge label={BLOCKED_BADGE} tone="danger" quiet />
      </Stack>
      <Text size="sm" tone="muted">{CHECK_ONLY}</Text>
    </Stack>
  );
}

export function CodeMethodView(props: CodeMethodViewProps) {
  const { templates, model } = props;
  return (
    <Stack gap={3}>
      <Warnings />
      <Picker {...props} />
      {templates.status === "loading" ? (
        <Skeleton label="Loading the templates" shape="rows" rows={6} slow={templates.slow} />
      ) : templates.status === "error" ? (
        <Notice tone="danger" title="The templates did not load" action={{ label: "Try again", onPress: props.onRetryTemplates }}>
          {templates.error?.message ?? "The templates did not answer."}
        </Notice>
      ) : model.template === null ? (
        <Text tone="muted">Choose a template above to start from its code. The check reads the code of the method; it never runs it.</Text>
      ) : (
        <Body {...props} />
      )}
    </Stack>
  );
}

function Picker({ templates, model, onTemplate }: CodeMethodViewProps) {
  const loaded = templates.data ?? [];
  const options: Option[] = loaded.map((template) => ({
    value: template.id,
    label: template.name,
    detail: template.summary,
    group: template.group === "templates" ? "Templates" : "Start from a built-in",
  }));
  const chosen = loaded.find((template) => template.id === model.template);
  return (
    <SettingList>
      <SettingRow label="Template" hint={chosen ? chosen.summary : "Text to start from: a template, or a built-in method written out as code."}>
        <BareField fixed>
          <Select
            label="Template"
            bare
            disabled={templates.status !== "full" || isChecking(model)}
            value={model.template ?? ""}
            placeholder="Choose a template"
            options={options}
            onChange={onTemplate}
          />
        </BareField>
      </SettingRow>
    </SettingList>
  );
}

function Body(props: CodeMethodViewProps) {
  const { model } = props;
  return (
    <Stack gap={3}>
      <Tabs
        label="Code method"
        tabs={CODE_TABS.map((tab) => ({ id: tab.id, label: tab.label }))}
        active={model.tab}
        onSelect={(id) => props.onTab(id === "params" || id === "sample" ? id : "editor")}
      >
        {model.tab === "editor" ? <Editor {...props} /> : model.tab === "params" ? <Params {...props} /> : <Sample {...props} />}
      </Tabs>
      <Check {...props} />
    </Stack>
  );
}

// -------------------------------------------------------------------------------------------------- Editor

function Editor({ model, onSource }: CodeMethodViewProps) {
  const problems = model.result?.problems ?? [];
  return (
    <Stack gap={2}>
      <TextArea
        label="Code of the method"
        mono
        rows={CODE_LINES}
        value={model.source}
        readOnly={isChecking(model)}
        onChange={onSource}
        hint="Python: a function method(returns, previous, ...) under @register_method. returns holds the members' daily net returns of the training window; previous holds the last weights, or none."
      />
      <Disclosure label="What this code may use" note="Four imports">
        <Stack gap={1}>
          <Stack direction="row" gap={1} wrap>
            {ALLOWED_IMPORTS.map((name) => (
              <Badge key={name} label={name} quiet />
            ))}
          </Stack>
          <Text size="sm" tone="muted">
            Nothing else: no numpy and no pandas, no relative import. These calls are banned: eval, exec, compile, open, __import__, globals, locals, vars, help and breakpoint, and every attribute that starts with an underscore.
          </Text>
          <Text size="sm" tone="muted">A method cannot call get_alpha, and it cannot read days after the training window ends.</Text>
        </Stack>
      </Disclosure>
      {model.result && problems.length > 0 && model.checked !== null ? (
        <Stack gap={1}>
          <Text size="sm" weight="medium">The code as checked</Text>
          <CodeView label="The code as checked" code={model.checked} marks={marksOf(problems)} visibleLines={CODE_LINES} {...(model.chosenLine === null ? {} : { chosenLine: model.chosenLine })} />
          {model.chosenLine === null ? null : <Text size="sm" tone="muted" announce>{`Line ${model.chosenLine} is marked in the code.`}</Text>}
        </Stack>
      ) : null}
    </Stack>
  );
}

// --------------------------------------------------------------------------------------------------- Params

function Params({ model }: CodeMethodViewProps) {
  if (model.result === null) {
    return <Text tone="muted">The parameters are read when the code is checked. Press Check to read them from the signature.</Text>;
  }
  const params = model.result.params;
  if (params.length === 0) {
    return (
      <Stack gap={2}>
        <Text tone="muted">This method has no parameters: its signature is only returns and previous.</Text>
        <RangeNote />
      </Stack>
    );
  }
  const columns: Column<Param>[] = [
    { key: "name", header: "Name", primary: true, keep: true, cell: (param) => <Text variant="mono" weight="medium" nowrap>{param.name}</Text> },
    { key: "type", header: "Type", cell: (param) => <Text variant="mono" size="sm">{param.type}</Text> },
    {
      key: "default",
      header: "Default",
      cell: (param) => {
        const text = defaultText(param.default);
        return text === "" ? <Text size="sm" tone="danger">None: a default is required</Text> : <Text variant="mono" size="sm">{text}</Text>;
      },
    },
    {
      key: "choices",
      header: "Choices",
      cell: (param) => (param.choices && param.choices.length > 0 ? <Text variant="mono" size="sm">{param.choices.join(", ")}</Text> : <Text tone="muted">-</Text>),
    },
    { key: "range", header: "Range", cell: () => <Text size="sm" tone="muted">Needs a new declaration</Text> },
  ];
  return (
    <Stack gap={2}>
      <Table label="Parameters of the method" columns={columns} rows={params} rowKey={(param) => param.name} dense />
      <RangeNote />
    </Stack>
  );
}

function RangeNote() {
  return (
    <Text size="sm" tone="muted">
      A range cannot be declared in code today: the signature gives a type and a default, nothing more. The Range column stays empty until a new declaration exists.
    </Text>
  );
}

// --------------------------------------------------------------------------------------------------- Sample

function Sample({ model }: CodeMethodViewProps) {
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text size="sm" tone="muted">No sample weights</Text>
      </Stack>
      <Notice tone="info" title="The sample check is check only">
        A code method is read, never run (D-124), so there are no weights on sample returns. The check looks at the code: its imports, the names it calls, the signature of method and a default for every parameter.
      </Notice>
      {model.result === null ? (
        <Text size="sm" tone="muted">Press Check to read the code.</Text>
      ) : (
        <Text size="sm" tone="muted">{model.result.ok ? "The last check passed. Nothing was run." : "The last check found problems. Nothing was run."}</Text>
      )}
    </Stack>
  );
}

// ---------------------------------------------------------------------------------------------------- Check

function Check(props: CodeMethodViewProps) {
  const { model } = props;
  const checking = isChecking(model);
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Button label="Check" icon="shield" busy={checking} disabled={model.source.trim() === ""} onPress={props.onCheck} />
        <Button label="Save" icon="file" variant="secondary" disabled onPress={() => undefined} />
        <Text size="sm" tone="muted">{saveReason(model)}</Text>
      </Stack>
      {checking ? <Text size="sm" tone="muted" announce>{model.slow ? "Still working..." : "Checking the code"}</Text> : null}
      {model.phase === "failed" && model.error ? (
        <Notice tone="danger" title="The check did not finish" action={{ label: "Try again", onPress: props.onCheck }}>
          {model.error}
        </Notice>
      ) : null}
      {model.result && isStale(model) && !checking ? (
        <Notice tone="warning" title="The result is out of date" action={{ label: "Check again", onPress: props.onCheck, variant: "secondary" }}>
          You changed the code after the check.
        </Notice>
      ) : null}
      {model.result ? <Outcome {...props} /> : <Text size="sm" tone="muted">Not checked yet. The check reads the code; it never runs it.</Text>}
    </Stack>
  );
}

function Outcome(props: CodeMethodViewProps) {
  const { model } = props;
  const result = model.result;
  if (!result) {
    return null;
  }
  if (result.ok && result.problems.length === 0) {
    const hash = pinnedHash(model) ?? result.hash;
    return (
      <Notice tone="success" title="The check passed">
        <Stack gap={1}>
          <Text>The code follows every rule of a method. It was not run, and nothing was saved.</Text>
          {hash ? (
            <Stack direction="row" gap={1} align="center" wrap>
              <Text size="sm" tone="muted">Source hash</Text>
              <Text variant="mono" size="sm">{hash}</Text>
            </Stack>
          ) : null}
        </Stack>
      </Notice>
    );
  }
  return <Problems {...props} />;
}

function Problems({ model, onLine, onMore }: CodeMethodViewProps) {
  const all = model.result?.problems ?? [];
  const { rows, total } = visibleProblems(all, model.pages);
  const errors = errorCount(all);
  const warnings = warningCount(all);
  const columns: Column<MethodProblem>[] = [
    { key: "line", header: "Line", primary: true, cell: (problem) => <Text variant="mono" weight="medium" nowrap>{`${problem.line}:${problem.column}`}</Text> },
    {
      key: "severity",
      header: "Kind",
      cell: (problem) => <Badge label={problem.severity === "error" ? "Error" : "Warning"} tone={problem.severity === "error" ? "danger" : "warning"} icon="alert" />,
    },
    { key: "code", header: "Rule", optional: true, keep: true, cell: (problem) => <Text variant="mono" size="sm" tone="muted" nowrap>{problem.code}</Text> },
    { key: "message", header: "Message", wide: true, cell: (problem) => <Text>{problem.message}</Text> },
    { key: "fix", header: "Fix", wide: true, optional: true, cell: (problem) => <Text size="sm" tone="muted">{problem.fix}</Text> },
  ];
  const remaining = total - rows.length;
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        {`${errors > 0 ? plural(errors, "error") : "No errors"} and ${warnings > 0 ? plural(warnings, "warning") : "no warnings"}. An error means the method is refused: no hash is pinned.`}
      </Text>
      <Table
        label="Problems"
        columns={columns}
        rows={rows}
        rowKey={(problem) => `${problem.line}:${problem.column}:${problem.code}`}
        onOpen={(problem) => onLine(problem.line)}
        openLabel={(problem) => `Show line ${problem.line} in the code`}
        dense
      />
      {remaining > 0 ? (
        <Stack gap={2}>
          <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.length)} of ${plural(total, "problem")}`}</Text>
          <Button label={`Show ${formatCount(Math.min(PROBLEM_PAGE, remaining))} more`} variant="secondary" fill onPress={onMore} />
        </Stack>
      ) : null}
    </Stack>
  );
}

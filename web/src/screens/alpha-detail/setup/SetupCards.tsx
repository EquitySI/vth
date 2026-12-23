import type { SetupDatasetRow, SetupParamRow, SetupTargetRow } from "../../../api/alphas";
import { Badge, Button, Card, Checkbox, DenseTable, Grid, KeyValue, NumberField, Select, SliderField, Stack, Text, TextField, type DenseColumn } from "../../../design/primitives";
import { formatCount } from "../../shared/format";
import { downloadAddress } from "../../datasets/entries";
import { pageAddress } from "../pageModel";
import { fmt, num } from "./setupModel";
import { PERIODS, periodOf, type PeriodKey } from "./setupTime";
import type { SectionProps } from "./SetupView";

// The Params, Data, Targets and Time of the setup. A value changes only inside the bounds the code declares (a value
// outside them is shown as typed and the engine refuses it); what the code does not declare is shown and not edited.

const isNumeric = (param: SetupParamRow) => param.kind === "int" || param.kind === "float";
const dash = (value: number | null) => (value === null ? "-" : fmt(value));

/** The ids of the checks of one kind, by the name after the colon: `bounds:lookback` is lookback. */
function namesOf(section: SectionProps, kinds: readonly string[]): Set<string> {
  return new Set(section.answer.checks.filter((check) => kinds.includes(check.kind)).map((check) => check.id.split(":").slice(1).join(":")));
}

/** How many values a ticked grid of a numeric parameter takes, by its step; 0 while the range does not read. */
function gridSize(param: SetupParamRow, from: string, to: string): number {
  const low = num(from);
  const high = num(to);
  const step = param.step ?? 1;
  if (Number.isNaN(low) || Number.isNaN(high) || high < low || step <= 0) {
    return 0;
  }
  return Math.floor((high - low) / step + 1e-9) + 1;
}

export function InTheCode({ section, context }: { section: SectionProps; context: string }) {
  return <Button label="In the code" context={context} variant="link" size="sm" onPress={() => section.onOpen(pageAddress(section.opened.answer.spec.name, "code"))} />;
}

export function ParamsCard(section: SectionProps) {
  const { opened, model, on, answer } = section;
  const { draft } = model;
  const { spec } = opened.answer;
  const wrong = namesOf(section, ["bounds"]);
  const set = (name: string) => (text: string) => on.act({ type: "value", name, text });
  const control = (param: SetupParamRow) => {
    const value = draft.values[param.name] ?? "";
    const bad = wrong.has(param.name);
    if (param.choices && param.choices.length > 0) {
      return <Select label={`Value of ${param.name}`} inline value={value} options={param.choices.map((choice) => ({ value: String(choice), label: String(choice) }))} onChange={set(param.name)} />;
    }
    if (param.kind === "bool") {
      return <Checkbox label={`Value of ${param.name}`} hideLabel checked={value === "true"} onChange={(checked) => set(param.name)(String(checked))} />;
    }
    if (!isNumeric(param)) {
      return <TextField label={`Value of ${param.name}`} compact mono value={value} onChange={set(param.name)} />;
    }
    if (param.min === null || param.max === null) {
      return <NumberField label={`Value of ${param.name}`} value={value} invalid={bad} onChange={set(param.name)} />;
    }
    return (
      <SliderField
        label={`Value of ${param.name}`}
        sliderLabel={`Slider of ${param.name}`}
        value={value}
        min={param.min}
        max={param.max}
        step={param.step ?? (param.kind === "int" ? 1 : (param.max - param.min) / 100)}
        invalid={bad}
        onChange={set(param.name)}
      />
    );
  };
  const cell = (param: SetupParamRow) => {
    const grid = draft.grid[param.name] ?? { on: false, from: "", to: "" };
    return (
      <Stack gap={1}>
        {control(param)}
        {grid.on ? (
          isNumeric(param) ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Text size="sm" tone="muted">Grid</Text>
              <NumberField label={`Grid of ${param.name}, from`} value={grid.from} invalid={wrong.has(param.name)} onChange={(text) => on.act({ type: "gridRange", name: param.name, end: "from", text })} />
              <Text size="sm" tone="muted">to</Text>
              <NumberField label={`Grid of ${param.name}, to`} value={grid.to} invalid={wrong.has(param.name)} onChange={(text) => on.act({ type: "gridRange", name: param.name, end: "to", text })} />
              <Text size="sm" tone="muted" variant="number">{`${formatCount(gridSize(param, grid.from, grid.to))} values`}</Text>
            </Stack>
          ) : (
            <Text size="sm" tone="muted">{param.kind === "bool" ? "Grid: both values" : `Grid: all ${param.choices?.length ?? 0} choices`}</Text>
          )
        ) : null}
      </Stack>
    );
  };
  const columns: DenseColumn<SetupParamRow>[] = [
    { key: "name", header: "Name", primary: true, cell: (param) => <Text variant="mono">{param.name}</Text>, share: 17 },
    { key: "type", header: "Type", cell: (param) => <Text size="sm" tone="muted" variant="mono">{param.kind}</Text>, drop: 2 },
    { key: "default", header: "Default", cell: (param) => <Text size="sm" variant="number">{String(param.default)}</Text>, align: "end", drop: 1 },
    { key: "min", header: "Min", cell: (param) => <Text size="sm" variant="number">{dash(param.min)}</Text>, align: "end", drop: 1 },
    { key: "max", header: "Max", cell: (param) => <Text size="sm" variant="number">{dash(param.max)}</Text>, align: "end", drop: 1 },
    { key: "step", header: "Step", cell: (param) => <Text size="sm" variant="number">{dash(param.step)}</Text>, align: "end", drop: 2 },
    { key: "choices", header: "Choices", cell: (param) => <Text size="sm" tone="muted" variant="mono">{param.choices?.map(String).join(", ") || "-"}</Text>, drop: 2 },
    { key: "value", header: "Value", cell, control: true, share: 34 },
    {
      key: "grid",
      header: "Grid",
      control: true,
      cell: (param) => (
        <Checkbox
          label={`Grid of ${param.name}`}
          hideLabel
          checked={draft.grid[param.name]?.on ?? false}
          onChange={(checked) => on.act({ type: "gridOn", name: param.name, on: checked })}
          disabled={(isNumeric(param) && (param.min === null || param.max === null)) || (!isNumeric(param) && param.kind !== "bool" && !param.choices?.length)}
        />
      ),
    },
  ];
  const perCell = answer.plans.grid.trials_per_cell;
  return (
    <Card
      title="Params"
      actions={
        <Stack direction="row" gap={3} align="center">
          <Text size="sm" variant="number" tone="muted" announce>
            {`${formatCount(perCell)} ${perCell === 1 ? "combination" : "combinations"}`}
          </Text>
          <InTheCode section={section} context="Params" />
        </Stack>
      }
    >
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          The code declares these parameters and the bounds each may move in. A value outside its bounds is refused; Grid turns a parameter into a range for a run grid. A parameter with no bounds in the code has no grid.
        </Text>
        {spec.params.length === 0 ? <Text tone="muted">This alpha has no parameters.</Text> : <DenseTable label="Params" columns={columns} rows={spec.params} rowKey={(param) => param.name} />}
      </Stack>
    </Card>
  );
}

function symbolsText(symbols: readonly string[]): string {
  if (symbols.length === 0) {
    return "-";
  }
  return symbols.length <= 3 ? symbols.join(", ") : `${symbols.slice(0, 3).join(", ")} +${symbols.length - 3}`;
}

/** How a dataset is put on the run's bars: its rule, "Same bar", or none declared (refused) with the bars it drops. */
function AlignmentCell({ dataset, refused }: { dataset: SetupDatasetRow; refused: boolean }) {
  const dropped = dataset.dropped_bars > 0 ? `${formatCount(dataset.dropped_bars)} bars dropped` : null;
  if (dataset.alignment === null) {
    return refused ? (
      <Stack gap={0}>
        <Badge label="None declared" tone="danger" icon="alert" />
        {dropped ? <Text size="sm" tone="danger" variant="number">{dropped}</Text> : null}
      </Stack>
    ) : (
      <Text size="sm" tone="muted">Same bar</Text>
    );
  }
  return (
    <Stack gap={0}>
      <Text size="sm">{dataset.alignment}</Text>
      {dropped ? <Text size="sm" tone="muted" variant="number">{dropped}</Text> : null}
    </Stack>
  );
}

/** A dataset of a community plugin is named `<owner>.<name>`. */
const isCommunity = (name: string) => name.split(".").length === 2;

export function DataCard(section: SectionProps) {
  const { opened, model, on } = section;
  const { spec } = opened.answer;
  const unaligned = namesOf(section, ["alignment"]);
  const columns: DenseColumn<SetupDatasetRow>[] = [
    {
      key: "name",
      header: "Dataset",
      primary: true,
      share: 24,
      cell: (dataset) => (
        <Stack direction="row" gap={2} align="center">
          <Text variant="mono">{dataset.name}</Text>
          {isCommunity(dataset.name) ? <Badge label="Community example" quiet /> : null}
        </Stack>
      ),
    },
    { key: "symbols", header: "Symbols", cell: (dataset) => <Text size="sm" variant="mono">{symbolsText(dataset.symbols)}</Text>, drop: 2 },
    { key: "fields", header: "Fields", cell: (dataset) => <Text size="sm" tone="muted" variant="mono">{dataset.fields.join(", ") || "-"}</Text>, drop: 1 },
    { key: "bar", header: "Bar", cell: (dataset) => <Text size="sm" variant="number">{dataset.bar ?? "-"}</Text> },
    { key: "stamped", header: "Stamped", cell: (dataset) => <Text size="sm">{dataset.stamped}</Text>, drop: 2 },
    { key: "read", header: "Read at", cell: (dataset) => <Text size="sm">{dataset.read_at}</Text> },
    { key: "alignment", header: "Alignment", cell: (dataset) => <AlignmentCell dataset={dataset} refused={unaligned.has(dataset.name)} /> },
    {
      key: "installed",
      header: "On this computer",
      control: true,
      cell: (dataset) =>
        dataset.installed ? (
          <Badge label="Installed" tone="success" icon="check" quiet />
        ) : (
          <Stack direction="row" gap={2} align="center">
            <Badge label="Not installed" tone="warning" icon="alert" />
            <Button label="Install" context={dataset.name} variant="link" size="sm" onPress={() => section.onOpen(downloadAddress(dataset.name))} />
          </Stack>
        ),
    },
  ];
  return (
    <Card title="Data" actions={<InTheCode section={section} context="Data" />}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          {opened.datasets === null
            ? "The code declares the data it reads: the symbols, the bar and the days. Each value is stamped and read at the close of its bar."
            : "This alpha has no data of its own. It reads the dataset chosen here."}
        </Text>
        <Text size="sm" tone="muted">
          A dataset on a coarser bar than the run's needs a rule (align_to) that puts it on the run's bars; without one its bars are dropped, never filled forward.
        </Text>
        {opened.datasets !== null ? (
          <Select
            label="Dataset"
            value={model.draft.dataset ?? ""}
            placeholder="Choose a dataset"
            options={opened.datasets.map((id) => ({ value: id, label: id }))}
            onChange={(name) => on.act({ type: "dataset", name })}
          />
        ) : null}
        {section.answer.spec.datasets.length > 0 ? <DenseTable label="Data" columns={columns} rows={section.answer.spec.datasets} rowKey={(dataset) => dataset.name} /> : null}
        {spec.datasets.length === 0 && opened.datasets !== null && opened.datasets.length === 0 ? <Text tone="muted">There is no dataset on this computer yet.</Text> : null}
      </Stack>
    </Card>
  );
}

function TargetCard({ target }: { target: SetupTargetRow }) {
  const perp = target.kind === "perp";
  const backtest = target.backtest ? (target.funding_not_modelled ? "yes (funding not modelled)" : "yes") : "no";
  return (
    <Card title={target.symbol} headingLevel={3} padding={3} tone="raised" actions={<Badge label={perp ? "Perpetual" : "Spot"} quiet />}>
      <Stack gap={2}>
        <KeyValue
          columns={1}
          items={[
            { label: "Venue", value: target.venue },
            { label: "Instrument", value: perp ? "Perpetual future" : "Spot" },
            { label: "Symbol", value: target.symbol, mono: true },
            ...(target.data_symbol !== null ? [{ label: "Data symbol", value: target.data_symbol, mono: true }] : []),
            ...(target.fills_at !== null ? [{ label: "Fills at", value: target.fills_at }] : []),
            ...(target.profile !== null ? [{ label: "Profile", value: target.profile, mono: true }] : []),
          ]}
        />
        {target.status === "unsupported" ? (
          <Badge label="Venue not supported" tone="danger" icon="alert" />
        ) : target.live ? (
          <Text size="sm" tone="muted">{`Backtest: ${backtest}. Live: yes`}</Text>
        ) : (
          <Stack gap={1}>
            <Stack direction="row" gap={2} align="center" wrap>
              <Badge label="Not available yet" tone="warning" icon="alert" />
              <Text size="sm">{`Backtest: ${backtest}. Live: not available yet`}</Text>
            </Stack>
            <Button label="Trade live" context={target.symbol} variant="secondary" size="sm" disabled onPress={() => undefined} />
          </Stack>
        )}
      </Stack>
    </Card>
  );
}

export function TargetsCard(section: SectionProps) {
  return (
    <Card title="Targets" actions={<InTheCode section={section} context="Targets" />}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">The code declares what it trades, apart from the data it reads: the venue, the instrument and the symbol. Several targets are allowed.</Text>
        <Grid min={260} gap={3}>
          {section.answer.spec.targets.map((target) => (
            <TargetCard key={target.id} target={target} />
          ))}
        </Grid>
      </Stack>
    </Card>
  );
}

export function TimeCard(section: SectionProps) {
  const { model, on, answer } = section;
  const { draft } = model;
  const { time } = answer.spec;
  const dates = answer.checks.find((check) => check.kind === "dates");
  const warmup = answer.checks.find((check) => check.kind === "warmup");
  return (
    <Card title="Time" actions={<InTheCode section={section} context="Time" />}>
      <Stack gap={3}>
        <Text size="sm" tone="muted">
          {time.data_start && time.data_end
            ? `The code fixes the warmup and the bars the data can run at. The period and the bar are yours, inside the days the data holds, from ${time.data_start} to ${time.data_end}.`
            : "The code fixes the warmup and the bars the data can run at. The period and the bar are yours, inside the days the data holds."}
        </Text>
        <Grid min={150} gap={3}>
          <Select
            label="Period"
            value={periodOf(time, draft.start, draft.end)}
            options={PERIODS}
            onChange={(value) => on.act({ type: "period", spec: answer.spec, period: value as PeriodKey })}
          />
          <TextField
            label="Start"
            mono
            value={draft.start}
            placeholder={answer.setup.start ?? "YYYY-MM-DD"}
            error={dates ? "Check the dates" : warmup ? "Inside the warmup" : undefined}
            onChange={(text) => on.act({ type: "start", text })}
          />
          <TextField label="End" mono value={draft.end} placeholder={answer.setup.end ?? "YYYY-MM-DD"} error={dates ? "Check the dates" : undefined} onChange={(text) => on.act({ type: "end", text })} />
          <Select
            label="Bar"
            value={draft.bar}
            options={(time.bars.includes(draft.bar) ? time.bars : [draft.bar, ...time.bars]).map((bar) => ({ value: bar, label: bar === time.bar ? `${bar} (the code's)` : bar }))}
            onChange={(bar) => on.act({ type: "bar", bar })}
          />
        </Grid>
        <KeyValue
          columns="line"
          items={[
            { label: "Warmup", value: `${formatCount(time.warmup_bars)} bars${time.warmup_derived ? " (the longest lookback)" : ""}` },
            { label: "Timezone", value: time.timezone },
            { label: "Signal", value: "Stamped at bar close" },
          ]}
        />
      </Stack>
    </Card>
  );
}

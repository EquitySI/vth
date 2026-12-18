import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { BookChoices } from "../../design/contract/overview";
import {
  Badge,
  Button,
  Card,
  Columns,
  Grid,
  KeyValue,
  Notice,
  Screen,
  Segmented,
  Select,
  Skeleton,
  Spinner,
  Stack,
  Text,
  TextField,
  type Option,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { plural } from "../shared/format";
import {
  canCheck,
  canStart,
  checkIsCurrent,
  describeField,
  paramsOf,
  placedFields,
  problemsByField,
  weightTotal,
  MAX_LEGS,
  type BookForm,
  type BookModel,
  type LegForm,
} from "./book";

// S-36: the Book backtest form (Spec 16 section 18.33, Spec 10 section 13). One base currency and one or
// two legs, each on its own profile and dataset, with an alpha or a hedge of the other leg. Check runs the
// engine's validation and computes nothing; Start becomes a job once Check passes for these values.

export interface BookFormViewProps {
  /** The profile, dataset and alpha pickers. */
  choices: ScreenState<BookChoices>;
  model: BookModel;
  onBook: (patch: Partial<Omit<BookForm, "legs">>) => void;
  onLeg: (index: number, patch: Partial<LegForm>) => void;
  onAddLeg: () => void;
  onRemoveLeg: (index: number) => void;
  onCheck: () => void;
  onStart: () => void;
  onRetry: () => void;
  onOpen: (address: string) => void;
}

const BLANK: Option = { value: "", label: "Choose..." };

function profileOptions(choices: BookChoices): Option[] {
  return [
    BLANK,
    ...choices.profiles.map((profile) => ({
      value: profile.id,
      label: profile.id,
      detail: profile.valid ? `${profile.kind}, ${profile.currency}` : "has problems",
      disabled: !profile.valid,
    })),
  ];
}

function datasetOptions(choices: BookChoices): Option[] {
  return choices.datasets.length === 0
    ? [{ value: "", label: "No dataset yet" }]
    : [
        BLANK,
        ...choices.datasets.map((dataset) => ({
          value: dataset.id,
          label: dataset.id,
          detail: `${plural(dataset.symbols, "symbol")}, ${dataset.interval}, ${dataset.start} to ${dataset.end}`,
        })),
      ];
}

/** The symbols of the leg's dataset. A symbol it does not have stays in the list, marked, so the problem
 * the check reports is the value the person sees. */
function symbolOptions(symbols: readonly string[], chosen: string): Option[] {
  const extra: Option[] = chosen !== "" && !symbols.includes(chosen) ? [{ value: chosen, label: chosen, detail: "not in this dataset" }] : [];
  return [BLANK, ...symbols.map((symbol) => ({ value: symbol, label: symbol })), ...extra];
}

function currencyOptions(choices: BookChoices): Option[] {
  const currencies = choices.profiles.map((profile) => profile.currency).filter((currency) => currency !== "");
  return [...new Set(currencies)].map((currency) => ({ value: currency, label: currency }));
}

export function BookFormView(props: BookFormViewProps) {
  const { choices, onOpen } = props;
  const screen = {
    title: "New book backtest",
    subtitle: "One base currency, one or two legs, each on its own profile and data",
    back: { label: "Back to Runs", onPress: () => onOpen("/research/runs") },
  };
  if (choices.status === "loading") {
    return (
      <Screen {...screen}>
        <Columns
          main={
            <>
              <Card title="Book">
                <Skeleton label="Loading the profiles, datasets and alphas" shape="rows" rows={3} slow={choices.slow} />
              </Card>
              <Card title="Leg 1">
                <Skeleton label="Loading the leg" shape="rows" rows={3} />
              </Card>
            </>
          }
          side={
            <>
              <Card title="Book limits">
                <Skeleton label="Loading the limits" shape="rows" rows={2} />
              </Card>
              <Card title="Check and start">
                <Skeleton label="Loading the check" shape="rows" rows={2} />
              </Card>
            </>
          }
        />
      </Screen>
    );
  }
  if (choices.data === null) {
    return (
      <Screen {...screen}>
        <ErrorNotice
          title="The profiles, datasets and alphas did not load"
          error={choices.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={props.onRetry}
        />
      </Screen>
    );
  }
  return <Form {...props} choices={choices.data} screen={screen} />;
}

function Form({ choices, model, screen, ...props }: Omit<BookFormViewProps, "choices"> & { choices: BookChoices; screen: { title: string; subtitle: string; back: { label: string; onPress: () => void } } }) {
  const { form } = model;
  const result = model.check.result;
  const problems = result?.problems ?? [];
  const by = problemsByField(problems);
  const placed = placedFields(form);
  const noData = choices.datasets.length === 0;
  const total = weightTotal(form);
  return (
    <Screen {...screen}>
      {model.startError ? (
        <Notice tone="danger" title="The book did not start" action={{ label: "Try again", onPress: props.onStart }}>
          {`${model.startError} Nothing was started; your book is as you left it.`}
        </Notice>
      ) : null}
      {problems.length > 0 ? (
        <Notice tone="danger" title={`The check found ${plural(problems.length, "problem")}`}>
          <Stack gap={1}>
            <Text>{`${problems.map((problem) => describeField(problem.field, form)).join(", ")}. Each one is marked under its field. Fix them and check again; Start stays off until the check passes.`}</Text>
            {/* A problem with no control of its own (the check could not run, a field the form has no place for) is said in full here. */}
            {problems
              .filter((problem) => !placed.has(problem.field))
              .map((problem, at) => (
                <Text key={`${problem.field}:${at}`} size="sm">{`${describeField(problem.field, form)}: ${problem.message}`}</Text>
              ))}
          </Stack>
        </Notice>
      ) : null}
      <Columns
        main={
          <>
            <Card title="Book">
              <Grid min={200} gap={3}>
                <TextField
                  label="Name"
                  mono
                  value={form.name}
                  hint="Lowercase letters, digits and underscores"
                  error={by.name}
                  onChange={(name) => props.onBook({ name })}
                />
                <Select label="Currency" value={form.currency} options={currencyOptions(choices)} error={by.currency} onChange={(currency) => props.onBook({ currency })} />
                <TextField
                  label="Initial cash"
                  mono
                  inputMode="decimal"
                  value={form.initialCash}
                  suffix={form.currency}
                  error={by.initial_cash}
                  onChange={(initialCash) => props.onBook({ initialCash })}
                />
              </Grid>
              <Grid min={200} gap={3}>
                <TextField label="Start" mono placeholder="YYYY-MM-DD" value={form.start} error={by.start ?? by.interval} onChange={(start) => props.onBook({ start })} />
                <TextField label="End" mono placeholder="YYYY-MM-DD" value={form.end} error={by.end} onChange={(end) => props.onBook({ end })} />
                <Stack gap={1} align="start">
                  <Text size="sm" tone="muted">
                    Fill at
                  </Text>
                  <Segmented
                    label="Fill at"
                    value={form.fillAt}
                    options={[
                      { value: "NEXT_OPEN", label: "Next open" },
                      { value: "NEXT_CLOSE", label: "Next close" },
                    ]}
                    onChange={(fillAt) => props.onBook({ fillAt: fillAt === "NEXT_CLOSE" ? "NEXT_CLOSE" : "NEXT_OPEN" })}
                  />
                  <Text size="sm" tone="muted">
                    Daily bars only (1d), decisions on the days every leg trades.
                  </Text>
                </Stack>
              </Grid>
            </Card>
            {noData ? (
              <Notice
                tone="warning"
                title="Download data first"
                action={{ label: "Download data", onPress: () => props.onOpen("/research/datasets/download") }}
              >
                A leg trades the symbols of a dataset, and there is none yet. Download one, then come back: your book stays as you typed it.
              </Notice>
            ) : null}
            {by.legs ? (
              <Notice tone="danger" icon="alert" title="Legs">
                {by.legs}
              </Notice>
            ) : null}
            {form.legs.map((leg, index) => (
              <LegCard key={index} index={index} leg={leg} form={form} choices={choices} by={by} {...props} />
            ))}
            {form.legs.length < MAX_LEGS ? (
              <Stack direction="row" gap={3} align="center" wrap>
                <Button label="Add leg" icon="plus" variant="secondary" onPress={props.onAddLeg} />
                <Text size="sm" tone="muted">
                  One leg is the minimum; a second leg trades an alpha of its own or hedges the first.
                </Text>
              </Stack>
            ) : null}
          </>
        }
        side={
          <>
            <Card title="Book limits">
              <Stack gap={3}>
                <TextField
                  label="Max net exposure"
                  mono
                  inputMode="decimal"
                  suffix="%"
                  value={form.maxNetExposure}
                  error={by["risk.max_net_exposure"]}
                  onChange={(maxNetExposure) => props.onBook({ maxNetExposure })}
                />
                <TextField
                  label="Max gross leverage"
                  mono
                  inputMode="decimal"
                  suffix="x"
                  value={form.maxGrossLeverage}
                  error={by["risk.max_gross_leverage"]}
                  onChange={(maxGrossLeverage) => props.onBook({ maxGrossLeverage })}
                />
                <TextField
                  label="Max drawdown"
                  mono
                  inputMode="decimal"
                  suffix="%"
                  value={form.maxDrawdown}
                  hint="The book stops when it falls this far from its peak."
                  error={by["risk.max_drawdown_pct"]}
                  onChange={(maxDrawdown) => props.onBook({ maxDrawdown })}
                />
              </Stack>
            </Card>
            <Card title="Check and start">
              <CheckPanel
                model={model}
                total={total}
                ready={canCheck(form)}
                unplaced={problems.filter((problem) => !placed.has(problem.field)).length}
                onCheck={props.onCheck}
                onStart={props.onStart}
              />
            </Card>
          </>
        }
      />
    </Screen>
  );
}

function LegCard({
  index,
  leg,
  form,
  choices,
  by,
  onLeg,
  onRemoveLeg,
}: Pick<BookFormViewProps, "onLeg" | "onRemoveLeg"> & {
  index: number;
  leg: LegForm;
  form: BookForm;
  choices: BookChoices;
  by: Record<string, string>;
}) {
  const path = `legs[${index}]`;
  const dataset = choices.datasets.find((entry) => entry.id === leg.dataset);
  const alpha = choices.alphas.find((entry) => entry.name === leg.alpha);
  const hedgeable = form.legs.filter((other, at) => at !== index && other.kind === "alpha" && other.id !== "");
  const noData = choices.datasets.length === 0;
  const patch = (next: Partial<LegForm>) => onLeg(index, next);
  const hedge: ReactNode = (
    <Grid min={200} gap={3}>
      <Select
        label="Hedges leg"
        value={leg.hedgeLeg}
        options={[BLANK, ...hedgeable.map((other) => ({ value: other.id, label: other.id }))]}
        error={by[`${path}.hedge.leg`]}
        onChange={(hedgeLeg) => patch({ hedgeLeg })}
      />
      <TextField
        label="Ratio"
        mono
        inputMode="decimal"
        value={leg.ratio}
        hint="1 offsets the leg's exposure fully"
        error={by[`${path}.hedge.ratio`]}
        onChange={(ratio) => patch({ ratio })}
      />
      <Select
        label="Symbol"
        value={leg.symbol}
        options={symbolOptions(dataset?.symbol_ids ?? [], leg.symbol)}
        disabled={!dataset}
        hint={dataset ? `One symbol of ${dataset.id}` : "Choose the leg's dataset first"}
        error={by[`${path}.hedge.symbol`]}
        onChange={(symbol) => patch({ symbol })}
      />
    </Grid>
  );
  const trade: ReactNode = (
    <Grid min={170} gap={3}>
      <Select
        label="Alpha"
        value={leg.alpha}
        options={[BLANK, ...choices.alphas.map((entry) => ({ value: entry.name, label: entry.name }))]}
        error={by[`${path}.alpha`]}
        onChange={(name) => patch({ alpha: name, params: paramsOf(name, choices) })}
      />
      {(alpha?.params ?? []).map((param) => (
        <TextField
          key={param.name}
          label={param.name}
          mono
          hint={param.type}
          value={leg.params[param.name] ?? param.default}
          onChange={(value) => patch({ params: { ...leg.params, [param.name]: value } })}
        />
      ))}
    </Grid>
  );
  return (
    <Card
      title={`Leg ${index + 1}`}
      actions={index > 0 ? <Button label="Remove leg" icon="trash" variant="ghost" size="sm" context={leg.id} onPress={() => onRemoveLeg(index)} /> : undefined}
    >
      <Grid min={170} gap={3}>
        <TextField label="Leg id" mono value={leg.id} hint="Lowercase letters, digits, underscores" onChange={(id) => patch({ id })} />
        <TextField
          label="Weight"
          mono
          inputMode="decimal"
          suffix="%"
          value={leg.weight}
          hint="Its share of the initial cash"
          error={by[`${path}.weight`]}
          onChange={(weight) => patch({ weight })}
        />
        {index > 0 ? (
          <Stack gap={1} align="start">
            <Text size="sm" tone="muted">
              Leg trades
            </Text>
            <Segmented
              label={`Leg ${index + 1} trades`}
              value={leg.kind}
              options={[
                { value: "alpha", label: "Alpha" },
                { value: "hedge", label: "Hedge" },
              ]}
              onChange={(kind) => patch({ kind: kind === "hedge" ? "hedge" : "alpha", hedgeLeg: kind === "hedge" ? (hedgeable[0]?.id ?? "") : leg.hedgeLeg })}
            />
          </Stack>
        ) : null}
      </Grid>
      <Grid min={280} gap={3}>
        <Select
          label="Profile"
          value={leg.profile}
          options={profileOptions(choices)}
          error={by[`${path}.profile`] ?? by[`${path}.currency`]}
          onChange={(profile) => patch({ profile })}
        />
        <Select
          label="Dataset"
          value={leg.dataset}
          options={datasetOptions(choices)}
          disabled={noData}
          error={by[`${path}.dataset`]}
          onChange={(next) => patch({ dataset: next, symbol: "" })}
        />
      </Grid>
      {leg.kind === "hedge" ? hedge : trade}
      <Grid min={150} gap={3}>
        <TextField label="Max gross leverage" mono inputMode="decimal" suffix="x" value={leg.maxGrossLeverage} onChange={(maxGrossLeverage) => patch({ maxGrossLeverage })} />
        {leg.kind === "alpha" ? (
          <TextField label="Max asset weight" mono inputMode="decimal" suffix="%" value={leg.maxAssetWeight} onChange={(maxAssetWeight) => patch({ maxAssetWeight })} />
        ) : null}
        <TextField label="Max drawdown" mono inputMode="decimal" suffix="%" value={leg.maxDrawdown} onChange={(maxDrawdown) => patch({ maxDrawdown })} />
      </Grid>
    </Card>
  );
}

function CheckPanel({
  model,
  total,
  ready,
  unplaced,
  onCheck,
  onStart,
}: {
  model: BookModel;
  total: number;
  ready: boolean;
  /** Problems with no control of their own: only the summary at the top lists them. */
  unplaced: number;
  onCheck: () => void;
  onStart: () => void;
}) {
  const checking = model.check.status === "checking";
  const current = checkIsCurrent(model);
  const result = model.check.result;
  let status: ReactNode;
  if (checking) {
    status = (
      <Stack direction="row" gap={2} align="center">
        <Spinner label="Checking the book" />
        <Text announce>Checking the book...</Text>
      </Stack>
    );
  } else if (!result) {
    status = <Badge label="Not checked yet" tone="muted" />;
  } else if (!current) {
    status = <Badge label="Edited since the last check" tone="warning" icon="alert" />;
  } else if (result.ok) {
    status = <Badge label="Check passed" tone="success" icon="check" announce />;
  } else {
    status = <Badge label={`${plural(result.problems.length, "problem")} found`} tone="danger" icon="alert" announce />;
  }
  return (
    <Stack gap={3}>
      <KeyValue
        columns={1}
        items={[
          {
            label: "Weights",
            value:
              total === 100 ? (
                <Badge label="Add up to 100 %" tone="success" icon="check" />
              ) : (
                <Badge label={`Add up to ${total} %; they must add up to 100 %`} tone="danger" icon="alert" />
              ),
          },
          { label: "Check", value: status },
        ]}
      />
      {unplaced > 0 ? <Text size="sm" tone="muted">{`${plural(unplaced, "problem")} listed at the top has no field of its own.`}</Text> : null}
      <Stack direction="row" gap={2} wrap>
        <Button label="Check" icon="check" variant="secondary" busy={checking} disabled={!ready} onPress={onCheck} />
        <Button label="Start" icon="play" busy={model.starting} disabled={!canStart(model)} onPress={onStart} />
      </Stack>
      <Text size="sm" tone="muted">
        {ready
          ? "Check computes nothing; it only validates. Start runs the book as a job and opens its run."
          : "Choose a profile and a dataset for every leg, then check."}
      </Text>
    </Stack>
  );
}

import type { LibraryRow } from "../../design/contract/alphas";
import type { BuilderChoices } from "../../design/contract/strategies";
import {
  Badge,
  Button,
  DenseTable,
  EmptyState,
  Segmented,
  Select,
  Stack,
  Text,
  Toolbar,
  ToolbarSearch,
  type DenseColumn,
} from "../../design/primitives";
import { FIVE_HINTS, FIVE_LABELS, fiveMetrics } from "../runs/metrics";
import { EMPTY, formatCount, plural } from "../shared/format";
import { dayText } from "../strategy-shared/words";
import { Refused, StepBar, problemOf } from "./parts";
import { filtered, hasFilters, sorted } from "./library";
import { ReturnsPanel, type ReturnsState } from "./ReturnsPanel";
import { ReturnsNote } from "./ReturnsNote";
import { returnsBlocked, targetsOf } from "./returns";
import {
  MAX_CANDIDATES,
  NO_FILTERS,
  busy,
  type BuilderAction,
  type BuilderModel,
} from "./model";

// Step 1: the dataset and the profile first, then the alpha library, filtered in the page, with a tick per alpha.

export interface CandidatesStepProps {
  choices: BuilderChoices;
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  /** On to the correlation check, or past it for a strategy of one alpha or a Returns view. */
  onNext: () => unknown;
  /** The returns of the candidates as they are ticked now, and whether they are combined. */
  returns: ReturnsState;
  combined: boolean;
  onShowReturns: () => unknown;
}

type Form = Pick<CandidatesStepProps, "choices" | "model" | "dispatch">;

const SHARPE = ["0", "0.5", "1", "1.5"];
const DRAWDOWN = ["10", "20", "30", "40"];

function facts(choices: BuilderChoices, model: BuilderModel): string {
  const dataset = choices.datasets.find((entry) => entry.id === model.dataset);
  const profile = choices.profiles.find((entry) => entry.id === model.profile);
  return [
    dataset ? `${dataset.interval} bars, ${dayText(dataset.start)} to ${dayText(dataset.end)}` : "",
    profile?.currency ?? "",
  ]
    .filter(Boolean)
    .join(", ");
}

/** What each product is, in one line. */
const MEANING = {
  strategy: "Profiled and walk-forward, versioned and gated. It can run on an account.",
  returns: "The daily returns of alphas that trade one symbol, side by side.",
} as const;

function Product({ model, dispatch, combined }: Pick<CandidatesStepProps, "model" | "dispatch" | "combined">) {
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={3} align="center" wrap>
        <Segmented
          label="What to make"
          size="sm"
          value={model.product}
          options={[
            { value: "strategy", label: "Strategy", disabled: busy(model) },
            { value: "returns", label: "Returns view", disabled: busy(model) },
          ]}
          onChange={(product) => dispatch({ type: "product", product: product === "returns" ? "returns" : "strategy" })}
        />
        <Text size="sm" tone="muted">{MEANING[model.product]}</Text>
      </Stack>
      {model.product === "returns" ? <ReturnsNote combined={combined} /> : null}
    </Stack>
  );
}

/** The dataset and the profile every candidate runs on; for a Returns view the target symbol, and no profile. */
function Where({ choices, model, dispatch }: Form) {
  const locked = busy(model);
  if (model.product === "returns") {
    return (
      <Stack direction="row" gap={2} align="center" wrap>
        <Select
          label="Target symbol"
          inline
          searchable
          disabled={locked}
          value={model.target}
          placeholder="Choose a symbol"
          options={targetsOf(choices.datasets, model.target).map((target) => ({
            value: target.symbol,
            label: target.symbol,
            detail: target.datasets.length > 0 ? target.datasets.join(", ") : "In no dataset of this PC",
          }))}
          onChange={(target) => dispatch({ type: "target", target })}
        />
        <Text size="sm" tone="muted">Each candidate's own backtest of this symbol alone is read.</Text>
      </Stack>
    );
  }
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Select
        label="Dataset"
        inline
        disabled={locked}
        value={model.dataset}
        error={problemOf(model, "dataset")}
        options={choices.datasets.map((dataset) => ({
          value: dataset.id,
          label: dataset.id,
          detail: `${dataset.interval}, ${dayText(dataset.start)} to ${dayText(dataset.end)}`,
        }))}
        onChange={(id) => dispatch({ type: "dataset", id })}
      />
      <Select
        label="Profile"
        inline
        disabled={locked}
        value={model.profile}
        placeholder="Choose a profile"
        error={problemOf(model, "profile")}
        options={choices.profiles.map((profile) => ({ value: profile.id, label: profile.id, detail: profile.currency }))}
        onChange={(id) => dispatch({ type: "profile", id })}
      />
      <Text size="sm" tone="muted">{facts(choices, model)}</Text>
    </Stack>
  );
}

function Filters({ choices, model, dispatch, matching }: Form & { matching: number }) {
  const { filters } = model;
  const datasets = [...new Set(choices.library.flatMap((row) => row.datasets))].sort();
  const tags = [...new Set(choices.library.flatMap((row) => row.tags))].sort();
  const any = { value: "", label: "Any" };
  return (
    <Toolbar
      label="Filter the alphas"
      start={
        <Stack direction="row" gap={2} align="center" wrap>
          <ToolbarSearch label="Search alphas" placeholder="Name, description or tag" value={filters.query} onChange={(query) => dispatch({ type: "filter", patch: { query } })} />
          <Select
            label="Run on"
            inline
            value={filters.runOn}
            options={[any, ...datasets.map((id) => ({ value: id, label: id }))]}
            onChange={(runOn) => dispatch({ type: "filter", patch: { runOn } })}
          />
          <Select
            label="Sharpe at least"
            inline
            value={filters.sharpe}
            options={[any, ...SHARPE.map((value) => ({ value, label: value }))]}
            onChange={(sharpe) => dispatch({ type: "filter", patch: { sharpe } })}
          />
          <Select
            label="MDD at most"
            inline
            value={filters.drawdown}
            options={[any, ...DRAWDOWN.map((value) => ({ value, label: `${value} %` }))]}
            onChange={(drawdown) => dispatch({ type: "filter", patch: { drawdown } })}
          />
          {tags.length > 0 ? (
            <Select
              label="Tag"
              inline
              value={filters.tag}
              options={[any, ...tags.map((tag) => ({ value: tag, label: tag }))]}
              onChange={(tag) => dispatch({ type: "filter", patch: { tag } })}
            />
          ) : null}
          <Button label="Ticked only" variant="secondary" size="sm" pressed={filters.ticked} onPress={() => dispatch({ type: "filter", patch: { ticked: !filters.ticked } })} />
        </Stack>
      }
      end={
        <>
          <Text size="sm" tone="muted" announce>
            {hasFilters(filters) ? `${formatCount(matching)} of ${plural(choices.library.length, "alpha")}` : plural(choices.library.length, "alpha")}
          </Text>
          {hasFilters(filters) ? <Button label="Clear filters" variant="ghost" size="sm" onPress={() => dispatch({ type: "filter", patch: NO_FILTERS })} /> : null}
        </>
      }
    />
  );
}

function columns(model: BuilderModel): DenseColumn<LibraryRow>[] {
  const problems = model.refused?.problems ?? [];
  const lines = new Map<string, ReturnType<typeof fiveMetrics>>();
  const line = (row: LibraryRow) => {
    const known = lines.get(row.name);
    if (known) {
      return known;
    }
    const made = fiveMetrics(row.error ? null : row.metrics);
    lines.set(row.name, made);
    return made;
  };
  const figure = (at: number, key: string, extra: Partial<DenseColumn<LibraryRow>> = {}): DenseColumn<LibraryRow> => ({
    key,
    header: FIVE_LABELS[at] ?? key,
    hint: FIVE_HINTS[at],
    align: "end",
    ...extra,
    cell: (row) => {
      const entry = line(row)[at];
      const value = entry ? (typeof entry.value === "string" ? entry.value : entry.value.join(" / ")) : EMPTY;
      return (
        <Text variant="number" tone={at === 0 ? entry?.tone : undefined} nowrap>
          {value}
        </Text>
      );
    },
  });
  return [
    {
      key: "name",
      header: "Alpha",
      primary: true,
      sortable: true,
      cell: (row) => {
        const problem = problems.find((entry) => entry.alpha === row.name);
        return (
          <Stack direction="row" gap={2} align="center">
            <Text weight="medium">{row.name}</Text>
            {row.error ? <Badge label="Does not load" tone="danger" icon="alert" /> : null}
            {problem ? <Badge label="Refused" tone="danger" icon="alert" /> : null}
          </Stack>
        );
      },
    },
    {
      key: "about",
      header: "Description",
      drop: 1,
      clip: true,
      full: (row) => row.error ?? row.description,
      cell: (row) => {
        const problem = problems.find((entry) => entry.alpha === row.name);
        return (
          <Text size="sm" tone={row.error || problem ? "danger" : "muted"}>
            {problem?.message ?? row.error ?? (row.description || "No description")}
          </Text>
        );
      },
    },
    figure(0, "total_return", { sortable: true }),
    figure(1, "sharpe_ratio", { sortable: true }),
    figure(2, "max_drawdown", { sortable: true }),
    figure(3, "cost", { drop: 2 }),
    figure(4, "win_rate", { sortable: true, drop: 2 }),
    {
      key: "datasets",
      header: "Run on",
      cell: (row) => (
        <Text size="sm" tone="muted" nowrap>
          {row.datasets.length > 0 ? `on ${row.datasets.join(", ")}` : "not run yet"}
        </Text>
      ),
    },
  ];
}

export function CandidatesStep({ choices, model, dispatch, onNext, returns, combined, onShowReturns }: CandidatesStepProps) {
  const matching = sorted(filtered(choices.library, model), model.sort);
  const rows = matching.slice(0, model.shown);
  const more = matching.length - rows.length;
  const count = model.candidates.length;
  const locked = busy(model);
  const tickable = matching.filter((row) => !row.error && !model.candidates.includes(row.name)).map((row) => row.name);
  const problem = problemOf(model, "candidates");
  const making = model.product === "returns";
  const blocked = returnsBlocked(model.candidates, model.target);
  const reading = returns.status === "loading";
  const shown = returns.status === "ready";
  return (
    <>
      <Refused model={model} kind="fit" />
      <Refused model={model} kind="correlation" />
      <Product model={model} dispatch={dispatch} combined={combined} />
      <Where choices={choices} model={model} dispatch={dispatch} />
      {making ? (
        <ReturnsPanel state={returns} combined={combined} onRetry={onShowReturns} onMakeStrategy={() => dispatch({ type: "product", product: "strategy" })} />
      ) : null}
      <Filters choices={choices} model={model} dispatch={dispatch} matching={matching.length} />
      {rows.length === 0 ? (
        <EmptyState icon="search" title="No alphas match these filters" action={{ label: "Clear filters", onPress: () => dispatch({ type: "filter", patch: NO_FILTERS }), variant: "secondary" }}>
          <Text tone="muted">{count > 0 ? `The ${plural(count, "ticked alpha")} stay ticked.` : "Loosen a filter or search for another name."}</Text>
        </EmptyState>
      ) : (
        <DenseTable
          label="Alphas to choose from"
          columns={columns(model)}
          rows={rows}
          rowKey={(row) => row.name}
          picks={{
            picked: model.candidates,
            limit: MAX_CANDIDATES,
            locked,
            onToggle: (alpha) => dispatch({ type: "toggle", alpha }),
            label: (row) => `Tick ${row.name}`,
            disabled: (row) => row.error !== null,
          }}
          sort={{ key: model.sort.key, asc: model.sort.asc, onSort: (key) => dispatch({ type: "sort", key }) }}
        />
      )}
      {more > 0 ? (
        <Stack direction="row" gap={3} align="center" justify="center" wrap>
          <Text size="sm" tone="muted" announce>{`Showing ${formatCount(rows.length)} of ${formatCount(matching.length)} alphas`}</Text>
          <Button label={`Show ${Math.min(50, more)} more`} variant="secondary" size="sm" onPress={() => dispatch({ type: "more" })} />
        </Stack>
      ) : null}
      <StepBar
        label="Ticked candidates"
        note={
          <>
            <Text weight="medium" variant="number" announce>{`${count} of ${MAX_CANDIDATES} ticked`}</Text>
            <Text size="sm" tone={problem || count >= MAX_CANDIDATES ? "warning" : "muted"} lines={2}>
              {making ? (blocked ?? model.candidates.join(", ")) : problem ??
                (count === 0
                  ? "Tick 1 to 40 alphas. The fit runs each one again on the chosen dataset."
                  : count === 1
                    ? "A strategy of one alpha has weight 1: there is no correlation to check."
                    : count >= MAX_CANDIDATES
                      ? "That is the most a fit takes. Untick one to add another."
                      : model.candidates.join(", "))}
            </Text>
          </>
        }
      >
        {tickable.length > 1 && hasFilters(model.filters) && count + tickable.length <= MAX_CANDIDATES ? (
          <Button label={`Tick the ${tickable.length} shown`} variant="ghost" disabled={locked} onPress={() => dispatch({ type: "tick", alphas: tickable })} />
        ) : null}
        {count > 0 ? <Button label="Clear ticks" variant="ghost" disabled={locked} onPress={() => dispatch({ type: "untick-all" })} /> : null}
        {making ? (
          <>
            <Button label="Show returns" variant={shown ? "secondary" : "primary"} busy={reading} disabled={blocked !== null || reading} onPress={onShowReturns} />
            {shown ? <Button label="Continue to Combine" onPress={onNext} /> : null}
          </>
        ) : (
          <Button label={count === 1 ? "Continue to Combine" : "Check correlation"} disabled={count === 0 || locked} onPress={onNext} />
        )}
      </StepBar>
    </>
  );
}

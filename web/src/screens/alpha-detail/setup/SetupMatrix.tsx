import type { SetupLegRow, SetupProfileRow } from "../../../api/alphas";
import { Badge, Button, Card, DenseTable, Grid, KeyValue, ProgressBar, Select, Stack, StatusChip, Text, TextField, type DenseColumn } from "../../../design/primitives";
import { formatCount, formatPercent, formatRatio } from "../../shared/format";
import { runAddress } from "../pageModel";
import { bestOf, cellsOf, fmt, hasGrid, planText, type CellStatus } from "./setupModel";
import { InTheCode } from "./SetupCards";
import type { SectionProps } from "./SetupView";

// The Legs (only when the code declares them), the Profiles and the Run matrix of the setup. The matrix is a grid of
// symbols (rows) by profiles (columns); each cell counts the trials it will try, then shows how its run stands: queued,
// running with a bar, done with the Sharpe ratio of its best trial, or refused with the reason.

/** A cost of a profile; a cost below zero is paid to the trader. */
const costText = (value: number | null) => (value === null ? "-" : value < 0 ? `${fmt(value)} bps (a rebate)` : `${fmt(value)} bps`);

/** The ids of the checks of one kind on a leg: `leverage:leg1` is leg1. */
const legsOf = (answer: SectionProps["answer"], kind: string) => new Set(answer.checks.filter((check) => check.kind === kind).map((check) => check.id.split(":")[1]));

export function LegsCard(section: SectionProps) {
  const { answer, model, on } = section;
  const { spec } = answer;
  const { draft } = model;
  const above = legsOf(answer, "leverage");
  const card = (leg: SetupLegRow) => {
    const target = spec.targets.find((candidate) => candidate.id === leg.target);
    const perp = target?.kind === "perp";
    const side = leg.side === "short" ? "short" : "long";
    const chosen = draft.legProfiles[leg.id] ?? leg.profile;
    const cap = spec.profiles.find((profile) => profile.name === chosen)?.leverage_cap ?? null;
    const names = spec.profiles.map((profile) => profile.name);
    return (
      <Card key={leg.id} title={`${side === "short" ? "Short" : "Long"} ${target?.symbol ?? leg.target}`} headingLevel={3} padding={3} tone="raised" actions={<Badge label={perp ? "Perpetual" : "Spot"} quiet />}>
        <Stack gap={2}>
          <KeyValue
            columns="line"
            items={[
              { label: "Venue", value: target?.venue ?? leg.target },
              { label: "Weight", value: formatPercent(leg.weight, { decimals: 0 }) },
              { label: "Bar", value: leg.bar },
            ]}
          />
          <Grid min={150} gap={3}>
            <Select
              label={`Profile of the ${side} leg`}
              value={chosen}
              options={(names.includes(chosen) ? names : [chosen, ...names]).map((name) => ({ value: name, label: name }))}
              onChange={(profile) => on.act({ type: "legProfile", leg: leg.id, profile })}
            />
            <TextField
              label={`Leverage of the ${side} leg`}
              mono
              inputMode="decimal"
              suffix="x"
              value={draft.legLeverage[leg.id] ?? ""}
              hint={cap === null ? "The profile sets no cap" : `The profile caps it at ${fmt(cap)}x`}
              error={above.has(leg.id) ? "Above the profile's cap" : undefined}
              onChange={(text) => on.act({ type: "legLeverage", leg: leg.id, text })}
            />
          </Grid>
          {perp ? (
            leg.funding !== null ? (
              <Text size="sm" tone="muted">{`Funding paid and received from ${leg.funding}`}</Text>
            ) : (
              <Stack direction="row" gap={2} align="center" wrap>
                <Badge label="Funding not modelled" tone="danger" icon="alert" />
                <Text size="sm">This leg has no funding series, so the run is refused.</Text>
              </Stack>
            )
          ) : (
            <Text size="sm" tone="muted">A spot leg pays no funding.</Text>
          )}
        </Stack>
      </Card>
    );
  };
  return (
    <Card title="Legs" actions={<InTheCode section={section} context="Legs" />}>
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label="Legs open and close together" icon="link" />
          <Text size="sm" tone="muted">The code declares each leg with its target, side, weight and bar. Each leg runs under its own profile; its leverage stays inside that profile's cap.</Text>
        </Stack>
        <Grid min={320} gap={3}>
          {spec.legs.map(card)}
        </Grid>
      </Stack>
    </Card>
  );
}

function ProfileCard({ profile, onRemove }: { profile: SetupProfileRow; onRemove?: (() => void) | undefined }) {
  return (
    <Card
      title={profile.name}
      headingLevel={3}
      padding={3}
      tone="raised"
      actions={
        <Stack direction="row" gap={2} align="center">
          {profile.name.includes(".") ? <Badge label="Community example" quiet /> : null}
          {onRemove ? <Button label="Remove" context={profile.name} iconOnly icon="close" variant="ghost" size="sm" onPress={onRemove} /> : null}
        </Stack>
      }
    >
      <KeyValue
        columns="auto"
        items={[
          { label: "Fee", value: costText(profile.fee_bps) },
          { label: "Slippage", value: costText(profile.slippage_bps) },
          { label: "Leverage cap", value: profile.leverage_cap === null ? "-" : `${fmt(profile.leverage_cap)}x` },
          { label: "Funding", value: profile.funding_bps === null ? "Funding not modelled" : `${fmt(profile.funding_bps)} bps per 8 h` },
          { label: "Close rule", value: profile.close_rule ?? "-" },
        ]}
      />
    </Card>
  );
}

export function ProfilesCard(section: SectionProps) {
  const { answer, model, on } = section;
  const { spec } = answer;
  const legs = spec.legs.length > 0;
  const chosen = legs ? spec.legs.map((leg) => model.draft.legProfiles[leg.id] ?? leg.profile) : model.draft.profiles;
  const rows = spec.profiles.filter((profile) => chosen.includes(profile.name));
  const others = spec.profiles.filter((profile) => !chosen.includes(profile.name));
  return (
    <Card title="Profiles" actions={<InTheCode section={section} context="Profiles" />}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          {legs
            ? "Each leg runs under its own profile, chosen in the leg. A profile says what a trade costs."
            : "A profile says what a trade costs: the fee and the slippage applied, the leverage cap, the funding and the close rule. Add or remove one from the list the data allows."}
        </Text>
        {rows.length === 0 ? (
          <Text tone="danger">No profile is chosen: a run needs at least one. Add a profile below.</Text>
        ) : (
          <Grid min={300} gap={3}>
            {rows.map((profile) => (
              <ProfileCard key={profile.name} profile={profile} onRemove={legs ? undefined : () => on.act({ type: "profileRemove", name: profile.name })} />
            ))}
          </Grid>
        )}
        {!legs && others.length > 0 ? (
          <Select label="Add a profile" value="" placeholder="Choose a profile" options={others.map((profile) => ({ value: profile.name, label: profile.name }))} onChange={(name) => on.act({ type: "profileAdd", name })} />
        ) : null}
      </Stack>
    </Card>
  );
}

function CellView({ status, trials, onOpen }: { status: CellStatus | undefined; trials: number; onOpen: (address: string) => void }) {
  if (status === undefined) {
    return <Text size="sm" variant="number" tone="muted">{`${formatCount(trials)} ${trials === 1 ? "trial" : "trials"}`}</Text>;
  }
  switch (status.status) {
    case "queued":
      return <StatusChip label="Queued" tone="muted" icon="clock" />;
    case "running":
      return (
        <Stack gap={1}>
          <StatusChip label="Running" tone="info" icon="play" />
          <ProgressBar label="Trials done" value={status.total === 0 ? 0 : status.done / status.total} />
          <Text size="sm" variant="number" tone="muted">{`${formatCount(status.done)} of ${formatCount(status.total)} trials`}</Text>
        </Stack>
      );
    case "done":
      return (
        <Stack gap={0}>
          <Text size="sm" variant="number" weight="medium">{`Sharpe ratio ${formatRatio(status.sharpe)}`}</Text>
          <Text size="sm" tone="muted">{bestOf(status.trials)}</Text>
          {status.run_id ? <Button label={`Open run ${status.run_id}`} variant="link" size="sm" onPress={() => onOpen(runAddress(status.run_id ?? ""))} /> : null}
        </Stack>
      );
    case "refused":
      return <StatusChip label="Refused" tone="danger" reason={status.reason} reasonTitle="Why it was refused" />;
  }
}

export function MatrixCard({ opened, answer, model, onOpen }: SectionProps) {
  const { run, draft } = model;
  const { spec } = opened.answer;
  const cells = cellsOf(spec, draft);
  const profiles = [...new Set(cells.map((cell) => cell.profile))];
  const symbols = [...new Set(cells.map((cell) => cell.symbol))];
  const grid = hasGrid(spec, draft);
  const plan = answer.plans[grid ? "grid" : "one"];
  const shown = run.phase === "idle" ? plan.trials_per_cell : run.mode === "grid" ? answer.plans.grid.trials_per_cell : 1;
  const columns: DenseColumn<string>[] = [
    { key: "symbol", header: "Symbol", primary: true, cell: (symbol) => <Text variant="mono">{symbol === "*" ? "Every symbol" : symbol}</Text>, share: 18 },
    ...profiles.map((profile) => ({
      key: profile,
      header: profile,
      cell: (symbol: string) => <CellView status={run.cells[`${symbol}|${profile}`]} trials={shown} onOpen={onOpen} />,
    })),
  ];
  const done = Object.values(run.cells).filter((cell) => cell.status === "done").length;
  const total = Object.keys(run.cells).length;
  return (
    <Card title="Run matrix" actions={<Text size="sm" variant="number" tone="muted">{planText(plan)}</Text>}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">One run for each symbol under each profile. The params are shared by every run, and each result is read under its own symbol and profile.</Text>
        <DenseTable label="Run matrix" columns={columns} rows={symbols} rowKey={(symbol) => symbol} />
        {total > 0 && (run.phase === "done" || done > 0) ? (
          <Text size="sm" tone="muted" announce>
            {`${formatCount(done)} of ${formatCount(total)} runs done.`}
          </Text>
        ) : null}
      </Stack>
    </Card>
  );
}

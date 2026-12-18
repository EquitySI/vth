import type { SetupLegRow, SetupProfileRow } from "../../../api/alphas";
import { Badge, Button, Card, DenseTable, Grid, KeyValue, ProgressBar, Select, Stack, StatusChip, Text, type DenseColumn } from "../../../design/primitives";
import { formatCount, formatPercent, formatRatio } from "../../shared/format";
import { runAddress } from "../pageModel";
import { bestOf, cellsOf, fmt, hasGrid, planText, type CellStatus } from "./setupModel";
import type { SectionProps } from "./SetupView";

// The Legs (only when the code declares them), the Profiles and the Run matrix of the setup. The matrix is a grid of
// symbols (rows) by profiles (columns); each cell counts the trials it will try, then shows how its run stands: queued,
// running with a bar, done with the Sharpe ratio of its best trial, or refused with the reason.

const bps = (value: number | null) => (value === null ? "-" : `${fmt(value)} bps`);

export function LegsCard({ answer }: SectionProps) {
  const { spec } = answer;
  const card = (leg: SetupLegRow) => {
    const target = spec.targets.find((candidate) => candidate.id === leg.target);
    const perp = target?.kind === "perp";
    return (
      <Card key={leg.id} title={`${leg.side === "short" ? "Short" : "Long"} ${target?.symbol ?? leg.target}`} headingLevel={3} padding={3} tone="raised" actions={<Badge label={perp ? "Perpetual" : "Spot"} quiet />}>
        <Stack gap={2}>
          <KeyValue
            columns={1}
            items={[
              { label: "Venue", value: target?.venue ?? leg.target },
              { label: "Profile", value: leg.profile, mono: true },
              { label: "Weight", value: formatPercent(leg.weight, { decimals: 0 }) },
              { label: "Leverage", value: `${fmt(leg.leverage)}x` },
              { label: "Bar", value: leg.bar },
            ]}
          />
          {perp ? (
            leg.funding !== null ? (
              <Text size="sm" tone="muted">{`Funding from ${leg.funding}`}</Text>
            ) : (
              <Stack direction="row" gap={2} align="center" wrap>
                <Badge label="Funding not modelled" tone="danger" icon="alert" />
                <Text size="sm">This leg has no funding series, so the run is refused.</Text>
              </Stack>
            )
          ) : null}
        </Stack>
      </Card>
    );
  };
  return (
    <Card title="Legs">
      <Stack gap={2}>
        <Text size="sm" tone="muted">The code declares its legs: each trades one target under its own profile, and the legs run together as one book.</Text>
        <Grid min={260} gap={3}>
          {spec.legs.map(card)}
        </Grid>
      </Stack>
    </Card>
  );
}

export function ProfilesCard({ answer, model, on }: SectionProps) {
  const { spec } = answer;
  const legs = spec.legs.length > 0;
  const chosen = legs ? spec.legs.map((leg) => leg.profile) : model.draft.profiles;
  const rows = spec.profiles.filter((profile) => chosen.includes(profile.name));
  const others = spec.profiles.filter((profile) => !chosen.includes(profile.name));
  const columns: DenseColumn<SetupProfileRow>[] = [
    { key: "name", header: "Profile", primary: true, share: 24, cell: (profile) => <Text variant="mono">{profile.name}</Text> },
    { key: "fee", header: "Fee", align: "end", cell: (profile) => <Text size="sm" variant="number">{bps(profile.fee_bps)}</Text> },
    { key: "slippage", header: "Slippage", align: "end", cell: (profile) => <Text size="sm" variant="number">{bps(profile.slippage_bps)}</Text>, drop: 1 },
    { key: "leverage", header: "Leverage cap", align: "end", cell: (profile) => <Text size="sm" variant="number">{profile.leverage_cap === null ? "-" : `${fmt(profile.leverage_cap)}x`}</Text>, drop: 2 },
    { key: "funding", header: "Funding", cell: (profile) => <Text size="sm" tone="muted">{profile.funding_bps === null ? "Not modelled" : bps(profile.funding_bps)}</Text>, drop: 2 },
    {
      key: "remove",
      header: "",
      control: true,
      cell: (profile) =>
        legs ? null : (
          <Button label="Remove" context={profile.name} variant="ghost" size="sm" disabled={chosen.length <= 1} onPress={() => on.act({ type: "profileRemove", name: profile.name })} />
        ),
    },
  ];
  return (
    <Card title="Profiles">
      <Stack gap={2}>
        <Text size="sm" tone="muted">
          {legs
            ? "Each leg runs under the profile the code names for it."
            : "Each profile is a column of the run matrix: its fees differ, so every profile is read on its own. Funding is never counted as zero: a profile that does not model it says so."}
        </Text>
        <DenseTable label="Profiles" columns={columns} rows={rows} rowKey={(profile) => profile.name} />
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

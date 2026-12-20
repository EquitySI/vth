import type { SlotChoice } from "../../api/liveSlot";
import type { ScreenState } from "../../design/contract/common";
import type { AssignPreview } from "../../design/contract/strategies";
import { Badge, Heading, KeyValue, Notice, ProgressBar, Segmented, Select, Skeleton, Stack, Steps, Text, TextField, type Option } from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
import { formatDecimalString, plural } from "../shared/format";
import { doneSentence } from "./screen";
import { GateTable } from "./GateTable";
import {
  ALONE_NOTE,
  GATE_NAME,
  SOURCE_WORD,
  choiceMetricsText,
  choiceName,
  choosable,
  gateProgress,
  gatesReady,
  gatesText,
  membersWord,
  modeSentence,
  modeWord,
  needsAccountTyped,
  reviewSentence,
  type ChangeUi,
  type RunAccount,
  type RunSource,
} from "./run";
import { Gates, Orders, Summary } from "./SwitchView";

// The five steps of the change flow and what it shows while the assign is on its way, after it, and when it was refused.
// No step offers a path without the gates: the account takes a pick once every gate it asks for has passed.

const SOURCES: { value: RunSource; label: string }[] = [
  { value: "alpha", label: "Alpha" },
  { value: "strategy", label: "Strategy" },
  { value: "portfolio", label: "Portfolio (Not available yet)" },
];

export function SourceStep({ ui, laterReason, onSource }: { ui: ChangeUi; laterReason: string | null; onSource: (source: RunSource) => void }) {
  return (
    <Stack gap={3}>
      <Segmented label="What runs" value={ui.source} options={SOURCES} onChange={(value) => onSource(value as RunSource)} />
      {ui.source === "portfolio" ? (
        <Notice tone="info" icon="clock" title="Portfolio: not available yet">
          {laterReason ?? "A portfolio has no route in the engine yet: it is drawn for later."}
        </Notice>
      ) : ui.source === "alpha" ? (
        <Text>Run one alpha on this account. It runs as the newest saved strategy that holds it alone.</Text>
      ) : (
        <Text>Run a strategy: several alphas combined by their weights, as its newest saved version holds them.</Text>
      )}
      <Text size="sm" tone="muted">{ALONE_NOTE}</Text>
    </Stack>
  );
}

function choiceOption(choice: SlotChoice): Option {
  const blocked = choice.research_only ? "Research only: cannot run on an account" : choice.assign === null ? "No saved version of it alone" : null;
  return {
    value: choice.name,
    label: choiceName(choice),
    detail: blocked ?? choiceMetricsText(choice),
    disabled: !choosable(choice),
    hint: blocked ? undefined : `${gatesText(choice.gates)} gates`,
  };
}

export interface PickStepProps {
  ui: ChangeUi;
  choices: ScreenState<SlotChoice[]>;
  picked: SlotChoice | null;
  open: boolean;
  onQuery: (value: string) => void;
  onPick: (name: string) => void;
  onRetryChoices: () => void;
}

export function PickStep({ ui, choices, picked, open, onQuery, onPick, onRetryChoices }: PickStepProps) {
  const alpha = ui.source === "alpha";
  const found = choices.data ?? [];
  const unsaved = found.filter((choice) => choice.assign === null);
  return (
    <Stack gap={3}>
      <Select
        label={alpha ? "Choose an alpha" : "Choose a strategy"}
        value={ui.picked ?? ""}
        placeholder={alpha ? "Search alphas" : "Search strategies"}
        options={found.map(choiceOption)}
        search={{ query: ui.query, onQuery }}
        defaultOpen={open}
        onChange={onPick}
      />
      {choices.status === "loading" && found.length === 0 ? <Skeleton label={alpha ? "Loading the alphas" : "Loading the strategies"} shape="rows" rows={3} slow={choices.slow} /> : null}
      {choices.status === "error" ? (
        <Notice tone="danger" title="The list did not load" action={{ label: "Try again", onPress: onRetryChoices }}>
          {choices.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : null}
      {choices.status !== "loading" && choices.status !== "error" && found.length === 0 ? (
        <Text tone="muted">{ui.query.trim() ? `Nothing matches "${ui.query.trim()}".` : alpha ? "No alpha yet." : "No saved strategy yet."}</Text>
      ) : null}
      {alpha && unsaved.length > 0 ? (
        <Text size="sm" tone="muted">An alpha with no saved strategy of it alone cannot run yet: fit one with it as the only candidate, save it, then choose it here.</Text>
      ) : null}
      {picked ? <PickSummary choice={picked} /> : null}
    </Stack>
  );
}

function PickSummary({ choice }: { choice: SlotChoice }) {
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge label={SOURCE_WORD[choice.source]} tone="info" />
        <Text variant="mono" weight="bold">{choiceName(choice)}</Text>
        <Text size="sm" tone="muted">{membersWord(choice)}</Text>
      </Stack>
      {choice.description ? <Text size="sm" tone="muted">{choice.description}</Text> : null}
      <Text size="sm">{choiceMetricsText(choice)}</Text>
      {choice.assign === null ? <Text size="sm" tone="danger">{choice.gates[0]?.missing ?? "No saved version of it alone."}</Text> : null}
    </Stack>
  );
}

/** Where the choice trades: the symbols of the dataset its version pins (`live slot --choices`), read only. */
export function TargetStep({ choice }: { choice: SlotChoice }) {
  const { symbols } = choice.targets;
  const alpha = choice.source === "alpha";
  if (symbols.length === 0) {
    return (
      <Stack gap={2}>
        <Text>{`The symbols of ${choice.assign ?? choice.name} are not known here: the dataset its version pins is not on this PC.`}</Text>
        <Text size="sm" tone="muted">It trades the symbols of that dataset. Download it to see them here.</Text>
      </Stack>
    );
  }
  return (
    <Stack gap={2}>
      <Text>
        {alpha
          ? symbols.length === 1
            ? `This alpha trades 1 symbol: ${symbols[0] ?? ""}.`
            : `This alpha trades ${symbols.length} symbols, as its Setup says.`
          : `This strategy trades ${plural(symbols.length, "symbol")}.`}
      </Text>
      <Stack direction="row" gap={2} wrap>
        {symbols.map((symbol) => (
          <Badge key={symbol} label={symbol} />
        ))}
      </Stack>
      <Text size="sm" tone="muted">
        {alpha ? "The symbols come from the alpha's Setup. Change them there, not here." : "The symbols are those of the strategy. Change them on its page, not here."}
      </Text>
    </Stack>
  );
}

export function ModeStep({ choice, account }: { choice: SlotChoice; account: RunAccount }) {
  const { gates } = choice;
  const open = gates.filter((gate) => !gate.ok);
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text variant="mono">{account.key}</Text>
        <ModeBadge environment={account.environment} />
        <Text size="sm" tone="muted">{modeSentence(account.environment)}</Text>
      </Stack>
      <Text size="sm" tone="muted">
        {account.environment === "LIVE"
          ? "The mode is the account's: a live account asks for every gate, Reproduce, Paper, Decided bars, Sandbox and the Holdout look."
          : "The mode is the account's: a sandbox account asks for Reproduce and Paper."}
      </Text>
      {gatesReady(gates) ? null : (
        <Notice tone="warning" icon="lock" title={`${modeWord(account.environment)} is locked`}>
          <Stack gap={1}>
            <Text>Every gate must pass first. Still open:</Text>
            <KeyValue columns={1} items={open.map((gate) => ({ label: GATE_NAME[gate.gate], value: gateProgress(gate) }))} />
          </Stack>
        </Notice>
      )}
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="baseline" wrap>
          <Heading level={3}>Gates</Heading>
          <Text size="sm" tone="muted">{`${gatesText(gates)} passed`}</Text>
        </Stack>
        <GateTable gates={gates} label="Gates of the pick" />
      </Stack>
      <AccountFacts account={account} />
    </Stack>
  );
}

function AccountFacts({ account }: { account: RunAccount }) {
  return (
    <Stack gap={2}>
      <Heading level={3}>The account</Heading>
      <KeyValue
        columns="line"
        items={[
          { label: "Cash", value: `${formatDecimalString(account.cash)} ${account.currency}` },
          { label: "Buying power", value: `${formatDecimalString(account.buying_power)} ${account.currency}` },
          { label: "Limits", value: account.limits.length > 0 ? account.limits.join(", ") : "None set" },
        ]}
      />
    </Stack>
  );
}

export interface ReviewStepProps {
  ui: ChangeUi;
  choice: SlotChoice;
  account: RunAccount;
  /** Null until the preview of the pick answers. */
  preview: ScreenState<AssignPreview | null>;
  shownOrders: number;
  onMoreOrders: () => void;
  onRetryPreview: () => void;
  onType: (value: string) => void;
}

export function ReviewStep({ ui, choice, account, preview, shownOrders, onMoreOrders, onRetryPreview, onType }: ReviewStepProps) {
  const found = preview.data;
  return (
    <Stack gap={3}>
      <Heading level={3}>{reviewSentence(choice, account)}</Heading>
      {preview.status === "loading" || (!found && preview.status !== "error") ? (
        <Skeleton label="Previewing the change" shape="rows" rows={4} slow={preview.slow} />
      ) : !found ? (
        <Notice tone="danger" title="The preview did not load" action={{ label: "Try again", onPress: onRetryPreview }}>
          {preview.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : (
        <>
          <Summary preview={found} halted={account.halted} />
          <Gates preview={found} />
          <Orders preview={found} shown={shownOrders} onMore={onMoreOrders} />
        </>
      )}
      <Text size="sm" tone="muted">Nothing changes until you press Assign: it records the change with this preview's id, and the gates are checked again first.</Text>
      {needsAccountTyped(account) && found?.ok ? (
        <TextField label={`Type ${account.key} to confirm a live account`} value={ui.typed} onChange={onType} mono placeholder={account.key} />
      ) : null}
    </Stack>
  );
}

export function Assigning() {
  return (
    <Stack gap={3}>
      <Text>Assigning: the gates are checked again before anything is recorded.</Text>
      <Steps
        label="Steps of the assign"
        steps={[
          { id: "gates", label: "Check the gates again", state: "running" },
          { id: "record", label: "Record the assignment", state: "waiting" },
        ]}
      />
      <ProgressBar label="Assigning" />
    </Stack>
  );
}

export function Assigned({ preview }: { preview: AssignPreview }) {
  return (
    <Notice tone="success" title="Assigned">
      <Stack gap={1}>
        <Text>{doneSentence(preview)}</Text>
        <Text size="sm" tone="muted">{`Preview ${preview.preview_id}, recorded by ${preview.confirmed?.by ?? "you"}.`}</Text>
      </Stack>
    </Notice>
  );
}

export function Refused({ ui, onAgain }: { ui: ChangeUi; onAgain: () => void }) {
  return (
    <Notice tone="danger" title="Nothing changed: the assign was refused" action={{ label: "Back to the review", onPress: onAgain }}>
      {ui.failure?.message ?? "The PC did not answer."}
    </Notice>
  );
}

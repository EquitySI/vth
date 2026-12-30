import type { LiveSlot, SlotRun } from "../../api/liveSlot";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, Card, Divider, KeyValue, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { GateTable } from "../switch-version/GateTable";
import {
  ALONE_NOTE,
  SOURCE_WORD,
  gatesText,
  modeSentence,
  pendingText,
  recordText,
  runModeSentence,
  signalTimeText,
  sinceText,
  slotName,
  symbolsText,
} from "../switch-version/run";

// The Run section of an account (`live slot`): ONE slot, with a source of Alpha or Strategy (a portfolio is for later). A
// pure view of a ScreenState: what runs now, in which mode, since when, the change waiting for its
// bar, and each gate as numbers. Change opens the five-step flow; Roll back and Stop preview first, then confirm.

/** Names of a strategy's members listed before the rest is counted. */
const MEMBERS_SHOWN = 10;

export interface RunCardProps {
  /** A read after the first one brought a new last signal: it says New. */
  fresh?: boolean | undefined;
  account: string;
  slot: ScreenState<LiveSlot>;
  /** A stop is on its way. */
  stopping?: boolean | undefined;
  /** The stop failed: the account runs what it did. */
  failure?: string | undefined;
  onChange: () => void;
  onStop: () => void;
  onRollBack: () => void;
  onRetry: () => void;
}

function Members({ slot }: { slot: SlotRun }) {
  const shown = slot.member_names.slice(0, MEMBERS_SHOWN);
  const rest = slot.members - shown.length;
  return (
    <Stack gap={1}>
      <Text size="sm" tone="muted">{slot.source === "portfolio" ? plural(slot.members, "strategy", "strategies") : plural(slot.members, "alpha")}</Text>
      <Text size="sm" variant="mono">{shown.join(", ")}</Text>
      {rest > 0 ? <Text size="sm" tone="muted">{`And ${rest} more, on the strategy's page.`}</Text> : null}
    </Stack>
  );
}

function Running({ slot, environment, fresh }: { slot: SlotRun; environment: LiveSlot["environment"]; fresh: boolean }) {
  // The chosen symbols; else those of the last decided bar.
  const targets = slot.picked ?? slot.symbols;
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge label={SOURCE_WORD[slot.source]} tone="info" />
        <Text variant="mono" weight="bold">{slotName(slot)}</Text>
        {slot.run_mode === "paper" ? <Badge label="Paper" tone="info" /> : null}
        <Badge label={environment === "LIVE" ? "Live" : "Sandbox"} tone={environment === "LIVE" ? "danger" : "info"} dot />
        {slot.later ? <Badge label="Not available yet" tone="warning" icon="clock" /> : null}
        {slot.later ? <Badge label="Example" tone="muted" quiet /> : null}
      </Stack>
      <KeyValue
        columns="auto"
        items={[
          { label: targets.length === 1 ? "Target" : "Targets", value: symbolsText(targets), mono: targets.length > 0 },
          { label: "Mode", value: slot.run_mode ? runModeSentence(slot.run_mode, environment) : modeSentence(environment) },
          { label: "Since", value: sinceText(slot.since) },
          {
            label: "Last signal",
            value: slot.last_signal ? (
              <Stack direction="row" gap={2} align="center" wrap>
                <Text size="sm">{slot.last_signal.text}</Text>
                <Text size="sm" tone="muted">{signalTimeText(slot.last_signal.at)}</Text>
                {fresh ? <Badge label="New" tone="info" announce /> : null}
              </Stack>
            ) : (
              "None yet"
            ),
          },
        ]}
      />
      {slot.source === "alpha" ? null : <Members slot={slot} />}
      {slot.later ? (
        <Notice tone="info" icon="clock" title="A portfolio is not available yet">
          The engine has no portfolio to run: this is how the slot will look. It cannot be assigned today.
        </Notice>
      ) : null}
      <Stack gap={1}>
        <Stack direction="row" gap={2} align="baseline" wrap>
          <Text weight="medium">Gates</Text>
          <Text size="sm" tone="muted">{`${gatesText(slot.gates)} passed`}</Text>
        </Stack>
        <GateTable gates={slot.gates} label="Gates of what runs" />
      </Stack>
      <Text size="sm" tone="muted">{recordText(slot.record)}</Text>
    </Stack>
  );
}

function Empty({ onChange }: { onChange: () => void }) {
  return (
    <Stack gap={3}>
      <Text weight="medium">Nothing runs on this account</Text>
      <Text tone="muted">{ALONE_NOTE}</Text>
      <Stack direction="row" gap={2} wrap>
        <Button variant="primary" label="Choose what to run" popup="dialog" onPress={onChange} />
      </Stack>
    </Stack>
  );
}

export function RunCard({ account, slot: state, fresh = false, stopping = false, failure, onChange, onStop, onRollBack, onRetry }: RunCardProps) {
  const found = state.data;
  if (state.status === "loading" && !found) {
    return (
      <Card title="Run">
        <Skeleton label="Loading what runs" shape="detail" rows={3} slow={state.slow} />
      </Card>
    );
  }
  if (!found) {
    return (
      <Card title="Run">
        <Notice tone="danger" title="What runs did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Card>
    );
  }
  const slot = found.slot;
  const pending = pendingText(found.pending);
  return (
    <Card
      title="Run"
      actions={
        slot ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <Button variant="secondary" label="Change" context={account} popup="dialog" disabled={slot.later || stopping} onPress={onChange} />
            <Button variant="secondary" label="Roll back" context={account} popup="dialog" disabled={!slot.can_roll_back || slot.later || found.pending !== null || stopping} onPress={onRollBack} />
            <Button variant="secondary" label={stopping ? "Stopping..." : "Stop"} context={account} busy={stopping} disabled={slot.later || stopping} popup="dialog" onPress={onStop} />
          </Stack>
        ) : undefined
      }
    >
      <Stack gap={3}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="What runs could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {state.error.message}
          </Notice>
        ) : null}
        {failure ? (
          <Notice tone="danger" title="It was not stopped" action={{ label: "Try again", onPress: onStop }}>
            <Stack gap={1}>
              <Text>{failure}</Text>
              <Text>The account runs what it did.</Text>
            </Stack>
          </Notice>
        ) : null}
        {found.halted ? <Text size="sm" weight="medium">Halted: it sends no order until someone resumes the account.</Text> : null}
        {pending ? <Notice tone="info" icon="clock" title={pending}>The change is recorded; it takes effect at that bar.</Notice> : null}
        {slot && !slot.can_roll_back ? <Text size="sm" tone="muted">No earlier version to roll back to.</Text> : slot && found.pending ? <Text size="sm" tone="muted">Roll back is off while a change waits for its bar.</Text> : null}
        {slot ? <Running slot={slot} environment={found.environment} fresh={fresh} /> : <Empty onChange={onChange} />}
        {slot ? <Divider /> : null}
        {slot ? <Text size="sm" tone="muted">{ALONE_NOTE}</Text> : null}
      </Stack>
    </Card>
  );
}

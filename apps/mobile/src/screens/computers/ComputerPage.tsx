import type { Computer } from "../../design/contract/computers";
import { own, useT } from "../../design/i18n";
import { BottomSheet, Button, Dialog, EmptyState, GroupList, Notice, RowIcon, Screen, Section, Stack, Text, TextField, type GroupRow } from "../../design/primitives";
import { COMPUTER_STATE, ROUTE_WORDS, workWords } from "../app-shell/computers";
import { useBeside } from "../shared/BesideList";
import { useNow } from "../shared/clock";
import { formatAgo, formatDate } from "../shared/format";
import { ROUTE_TEXT, STATE_HELP } from "./words";

// One paired computer: whether it answers, how it is reached, and what this device can do with it: turn to it, call it
// something else, and forget it.

/** What is open over the page and how far it is. */
export type ComputerAsk =
  | { what: "rename"; name: string; busy: boolean; problem: string | null }
  | { what: "forget"; busy: boolean; problem: string | null };

export interface ComputerPageProps {
  computer: Computer;
  /** The app is on it. */
  current: boolean;
  /** It is being tried. */
  trying: boolean;
  /** No other one can be used. */
  last: boolean;
  ask: ComputerAsk | null;
  onUse: () => void;
  onPair: () => void;
  onRename: () => void;
  onName: (name: string) => void;
  onSave: () => void;
  onForget: () => void;
  onForgetYes: () => void;
  onClose: () => void;
  onBack: () => void;
}

/** A name is as long as a row can show in two lines. */
const NAME_MAX = 40;

function StateNotice({ computer, current, onUse, onPair }: Pick<ComputerPageProps, "computer" | "current" | "onUse" | "onPair">) {
  if (computer.state === "revoked") {
    const again = { label: "Pair it again", onPress: onPair };
    return computer.revoked_at ? (
      <Notice tone="warning" title="It does not accept this device any more" action={again}>
        {`This device was unpaired there on ${formatDate(computer.revoked_at)}. Pair it again to use it.`}
      </Notice>
    ) : (
      <Notice tone="warning" title="The key of the pairing is gone" action={again}>
        This device does not have it any more. Pair it again to use it.
      </Notice>
    );
  }
  const help = STATE_HELP[computer.state];
  return help ? (
    // On another computer "Use this computer" under it tries just the same.
    <Notice tone={computer.state === "reconnecting" ? "info" : "warning"} title={help.title} action={current ? { label: "Try again", onPress: onUse } : undefined}>
      {help.text}
    </Notice>
  ) : null;
}

export function ComputerPage(props: ComputerPageProps) {
  const { computer, current, trying, ask, onUse, onPair, onRename, onForget, onBack } = props;
  const beside = useBeside();
  const now = useNow();
  const { word, tone } = COMPUTER_STATE[trying ? "connecting" : computer.state];
  const fact = (id: string, title: string, value: string): GroupRow => ({ id, title, value });
  return (
    <Screen
      title={own(computer.name)}
      large
      status={{ tone, label: word, announce: true }}
      subtitle={workWords(computer) ?? undefined}
      back={beside ? undefined : { label: "Back to Computers", onPress: onBack }}
    >
      <Stack gap={5}>
        {trying ? null : <StateNotice computer={computer} current={current} onUse={onUse} onPair={onPair} />}
        {computer.state === "revoked" ? null : current && !trying ? (
          <Text tone="muted">The app is on this computer: every place shows its data.</Text>
        ) : (
          <Button variant="primary" fill icon="check" label="Use this computer" busy={trying} onPress={onUse} />
        )}
        <Section label="Connection">
          <GroupList
            label="Connection"
            rows={[
              ...(computer.route ? [{ id: "route", title: ROUTE_WORDS[computer.route], second: ROUTE_TEXT[computer.route], wrap: true }] : []),
              fact("address", "Address", computer.address),
              ...(computer.encryption ? [fact("encryption", "Encryption", computer.encryption)] : []),
              ...(computer.last_seen ? [fact("seen", "Last answered", formatAgo(computer.last_seen, now))] : []),
              fact("paired", "Paired on", formatDate(computer.paired_at)),
              ...(computer.version ? [fact("version", "Version", `vth ${computer.version}`)] : []),
            ]}
          />
        </Section>
        <Section label="This computer">
          <GroupList label="This computer" rows={[{ id: "rename", lead: <RowIcon name="edit" />, title: "Rename", second: "Only on this device", onPress: onRename }]} />
        </Section>
        <Stack direction="row" wrap>
          <Button variant="danger" icon="trash" label="Forget this computer" popup="dialog" onPress={onForget} />
        </Stack>
      </Stack>
      {ask?.what === "rename" ? <RenameSheet {...props} ask={ask} /> : ask?.what === "forget" ? <ForgetDialog {...props} ask={ask} /> : null}
    </Screen>
  );
}

function RenameSheet({ computer, ask, onName, onSave, onClose }: ComputerPageProps & { ask: Extract<ComputerAsk, { what: "rename" }> }) {
  const t = useT();
  const name = ask.name.trim();
  return (
    <BottomSheet
      title="Rename"
      onClose={onClose}
      dismissible={!ask.busy}
      footer={<Button variant="primary" fill label="Save" busy={ask.busy} disabled={name === "" || name === computer.name} onPress={onSave} />}
    >
      <Stack gap={4}>
        {ask.problem ? (
          <Notice tone="danger" title="The name was not saved">
            {ask.problem}
          </Notice>
        ) : null}
        <TextField label={t("Name on this device")} value={ask.name} onChange={onName} hint="The computer itself keeps its own name." maxLength={NAME_MAX} disabled={ask.busy} autoComplete="off" />
      </Stack>
    </BottomSheet>
  );
}

function ForgetDialog({ computer, current, last, ask, onForgetYes, onClose }: ComputerPageProps & { ask: Extract<ComputerAsk, { what: "forget" }> }) {
  return (
    <Dialog
      title={`Forget ${own(computer.name)}?`}
      tone="danger"
      icon="trash"
      dismissible={!ask.busy}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={ask.busy} onPress={onClose} />
          <Button variant="danger" label="Forget" context={own(computer.name)} busy={ask.busy} onPress={onForgetYes} />
        </>
      }
    >
      <Stack gap={3}>
        {ask.problem ? (
          <Notice tone="danger" title="It was not forgotten">
            {ask.problem}
          </Notice>
        ) : null}
        <Text>This device forgets its address and its key. To use it again you pair it again with a new code.</Text>
        <Text>On the computer everything stays and keeps running: the agents, the chats, the schedules and the live accounts.</Text>
        <Text>Agents and schedules you made from here stay on that computer.</Text>
        {computer.state === "revoked" ? null : <Text tone="muted">If it does not answer now, it still lists this device until you revoke it in Devices there.</Text>}
        {last ? <Text tone="muted">After this the app has no computer to show.</Text> : current ? <Text tone="muted">The app is on it now and turns to another one.</Text> : null}
      </Stack>
    </Dialog>
  );
}

/** An address of a computer that is not paired, or not any more. */
export function ComputerGone({ onBack }: { onBack: () => void }) {
  const beside = useBeside();
  return (
    <Screen title="Computer" large back={beside ? undefined : { label: "Back to Computers", onPress: onBack }}>
      <EmptyState icon="laptop" title="This computer is not paired" action={{ label: "See the computers", onPress: onBack }}>
        It was forgotten on this device, or the address is wrong.
      </EmptyState>
    </Screen>
  );
}

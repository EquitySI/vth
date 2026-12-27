import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import { own } from "../../design/i18n";
import { BottomSheet, Button, Dot, EmptyState, GroupCard, GroupList, Parts, Skeleton, Stack } from "../../design/primitives";
import { COMPUTER_STATE, ROUTE_WORDS, workWords } from "./computers";

// The computers this device is paired with, opened from the line under a page's title. A tap turns the app to that one; one
// that unpaired this device opens pairing. Adding one and the whole page are at the foot.

export interface ComputersSheetProps {
  state: ScreenState<Computer[]>;
  /** The one the app is on. */
  current: string | null;
  /** The one that is being tried. */
  opening: string | null;
  onOpen: (id: string) => void;
  onRetry: () => void;
  onPair: () => void;
  onAll: () => void;
  onClose: () => void;
}

export function ComputersSheet({ state, current, opening, onOpen, onRetry, onPair, onAll, onClose }: ComputersSheetProps) {
  const rows = (state.data ?? []).map((computer) => {
    const trying = computer.id === opening;
    const { word, tone } = COMPUTER_STATE[trying ? "connecting" : computer.state];
    return {
      id: computer.id,
      lead: <Dot tone={tone} label={word} bare />,
      title: own(computer.name),
      second: <Parts items={[word, trying ? null : workWords(computer), computer.route ? ROUTE_WORDS[computer.route] : null]} />,
      checked: computer.id === current,
      disabled: opening !== null,
      openLabel: computer.state === "revoked" ? "Pair it again" : undefined,
      onPress: () => (computer.state === "revoked" ? onPair() : onOpen(computer.id)),
    };
  });
  const list =
    state.status === "loading" ? (
      <Skeleton label="Loading the paired computers" shape="grouped" rows={3} slow={state.slow} />
    ) : state.status === "error" ? (
      <GroupCard>
        <EmptyState icon="alert" title="The computers did not load" headingLevel={3} action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message}
        </EmptyState>
      </GroupCard>
    ) : rows.length === 0 ? (
      <GroupCard>
        <EmptyState icon="laptop" title="No computer is paired" headingLevel={3}>
          Pair the computer that runs your agents to see it here.
        </EmptyState>
      </GroupCard>
    ) : (
      <GroupList label="Paired computers" rows={rows} />
    );
  return (
    <BottomSheet
      title="Computers"
      onClose={onClose}
      footer={
        <Stack gap={3}>
          <Button variant="primary" fill icon="plus" label="Pair a computer" onPress={onPair} />
          {rows.length > 0 ? <Button variant="secondary" fill label="Manage computers" onPress={onAll} /> : null}
        </Stack>
      }
    >
      {list}
    </BottomSheet>
  );
}

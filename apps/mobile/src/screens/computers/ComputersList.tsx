import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import { own } from "../../design/i18n";
import { Button, Dot, EmptyState, GroupCard, GroupList, Notice, Parts, Screen, Skeleton, Stack } from "../../design/primitives";
import { COMPUTER_STATE, ROUTE_WORDS, workWords } from "../app-shell/computers";
import { useNow } from "../shared/clock";
import { formatAgo, formatDate } from "../shared/format";

// The computers this device is paired with: each with its state, how it is reached and what waits there, and the one the app
// is on said in words.

export interface ComputersListProps {
  state: ScreenState<Computer[]>;
  /** The one the app is on. */
  current: string | null;
  /** The one being tried. */
  opening: string | null;
  /** The one whose page is open beside the list. */
  open: string | null;
  onOpen: (id: string) => void;
  onPair: () => void;
  onRetry: () => void;
  onBack: () => void;
}

/** Since when a computer is away: null while it answers. */
function awaySince(computer: Computer, now: Date): string | null {
  if (computer.state === "revoked" && computer.revoked_at) {
    return `Unpaired on ${formatDate(computer.revoked_at)}`;
  }
  return (computer.state === "unreachable" || computer.state === "revoked") && computer.last_seen ? `Last answered ${formatAgo(computer.last_seen, now)}` : null;
}

export function ComputersList({ state, current, opening, open, onOpen, onPair, onRetry, onBack }: ComputersListProps) {
  const now = useNow();
  const rows = (state.data ?? []).map((computer) => {
    const { word, tone } = COMPUTER_STATE[computer.id === opening ? "connecting" : computer.state];
    const more = [computer.id === current ? "The app is on it" : null, awaySince(computer, now)].filter((part) => part !== null);
    return {
      id: computer.id,
      lead: <Dot tone={tone} label={word} bare />,
      title: own(computer.name),
      second: <Parts items={[word, workWords(computer), computer.route ? ROUTE_WORDS[computer.route] : null]} />,
      meta: more.length > 0 ? <Parts items={more} /> : undefined,
      wrap: true,
      current: computer.id === open,
      onPress: () => onOpen(computer.id),
    };
  });
  return (
    <Screen title="Computers" large back={{ label: "Back to Settings", onPress: onBack }}>
      <Stack gap={5}>
        {state.status === "loading" ? (
          <Skeleton label="Loading the paired computers" shape="grouped" rows={3} slow={state.slow} />
        ) : !state.data ? (
          <Notice tone="danger" title="The computers did not load" action={{ label: "Try again", onPress: onRetry }}>
            {state.error?.message}
          </Notice>
        ) : rows.length === 0 ? (
          <GroupCard>
            <EmptyState icon="laptop" title="No computer is paired">
              Pair the computer that runs your agents to see it here.
            </EmptyState>
          </GroupCard>
        ) : (
          <GroupList label="Paired computers" rows={rows} />
        )}
        {state.data ? <Button variant="primary" fill icon="plus" label="Pair a computer" popup="dialog" onPress={onPair} /> : null}
      </Stack>
    </Screen>
  );
}

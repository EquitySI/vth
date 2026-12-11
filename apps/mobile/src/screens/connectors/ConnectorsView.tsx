import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { AccountRow, ConnectorsList } from "../../design/contract/connectors";
import { Grid, Heading, Notice, Screen, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { errorText } from "../overview/HaltSheet";
import { formatClock, plural } from "../shared/format";
import { GROUP_LABEL, buildAccountCenter, type PlacedGroup } from "./center";
import { VenueCardView } from "./VenueCardView";

// S-18 on the phone and the tablet: the account center (Spec 16 section 18.18), a pure view of the two commands it is built
// from, `connectors list` and `connectors accounts`, each its own ScreenState because each can fail alone. The PC adds and
// signs in accounts; the app only looks.

export interface ConnectorsViewProps {
  list: ScreenState<ConnectorsList>;
  accounts: ScreenState<AccountRow[]>;
  /** The venue whose card is open, listing its accounts. */
  open: string | null;
  onRetry: () => void;
  onToggle: (venue: string) => void;
  onOpenAccount: (key: string) => void;
}

function Group({ group, known, children }: { group: PlacedGroup; known: boolean; children: ReactNode }) {
  const note = <Text size="sm" tone="muted">{known ? `${group.connected} of ${group.venues.length} connected` : plural(group.venues.length, "venue")}</Text>;
  return (
    <Section label={group.label} note={note}>
      {children}
    </Section>
  );
}

export function ConnectorsView({ list, accounts, open, onRetry, onToggle, onOpenAccount }: ConnectorsViewProps) {
  if (list.status === "loading") {
    return (
      <Screen title="Accounts" large views>
        <Stack gap={5}>
          {(["stock_brokers", "crypto_exchanges"] as const).map((group) => (
            <Stack key={group} gap={3}>
              <Heading level={2}>{GROUP_LABEL[group]}</Heading>
              <Skeleton label={`Loading ${GROUP_LABEL[group].toLowerCase()}`} shape="cards" rows={2} slow={list.slow} />
            </Stack>
          ))}
        </Stack>
      </Screen>
    );
  }
  if (list.data === null) {
    return (
      <Screen title="Accounts" large views>
        <Notice tone="danger" title="The accounts did not load" action={{ label: "Try again", onPress: onRetry }}>
          {list.error ? errorText(list.error) : "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const rows = accounts.data;
  const known = rows !== null;
  const center = buildAccountCenter({ ...list.data, accounts: rows ?? [] });
  const connectedVenues = center.groups.reduce((sum, group) => sum + group.connected, 0);
  return (
    <Screen
      title="Accounts"
      large
      views
      subtitle={known && center.accounts > 0 ? `${plural(center.accounts, "account")} on ${plural(connectedVenues, "venue")}` : list.fetched_at ? `Updated ${formatClock(list.fetched_at)} UTC` : undefined}
    >
      {accounts.error !== null && rows === null ? (
        <Notice tone="danger" title="The accounts did not load" action={{ label: "Try again", onPress: onRetry }}>
          {`${errorText(accounts.error)} The venues are shown without their state.`}
        </Notice>
      ) : null}
      {accounts.stale && accounts.error ? (
        <Notice tone="warning" title="The accounts could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {errorText(accounts.error)}
        </Notice>
      ) : null}
      {known && center.accounts === 0 ? (
        <Notice tone="info" title="No accounts yet" icon="plug">
          Add one on the PC: Accounts, Add account.
        </Notice>
      ) : null}
      <Stack gap={5}>
        {center.groups.map((group) => (
          <Group key={group.group} group={group} known={known}>
            <Grid min={320} gap={3}>
              {group.venues.map((card) => (
                <VenueCardView key={card.venue} card={card} group={group.group} known={known} open={open === card.venue} onToggle={() => onToggle(card.venue)} onOpenAccount={onOpenAccount} />
              ))}
            </Grid>
          </Group>
        ))}
      </Stack>
    </Screen>
  );
}

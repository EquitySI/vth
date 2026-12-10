import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { AccountRow, ConnectorsList } from "../../design/contract/connectors";
import {
  Button,
  Card,
  Grid,
  Heading,
  Notice,
  Screen,
  Section,
  Skeleton,
  Stack,
  Stat,
  Text,
  useDevice,
} from "../../design/primitives";
import { formatClock, formatCount, plural } from "../shared/format";
import { AddAccountDialog } from "./AddAccountDialog";
import { STATUS_WORD } from "./badges";
import { GROUP_LABEL, buildAccountCenter, type PlacedCard, type PlacedGroup } from "./center";
import type { ConnectorsUi, StatusChange } from "./screen";
import { VenueCardView } from "./VenueCardView";

// S-18: the account center (Spec 16 section 18.18). A pure view of the two commands it is built from,
// `connectors list` and `connectors accounts`, each its own ScreenState because each can fail alone. The
// PC adds accounts; the tablet and the phone only look (Spec 30 section 4.1).

export interface ConnectorsViewProps {
  list: ScreenState<ConnectorsList>;
  accounts: ScreenState<AccountRow[]>;
  ui: ConnectorsUi;
  /** Statuses that changed while the page was open: said in words above the cards and announced. */
  changes?: readonly StatusChange[] | undefined;
  /** The account open beside the list (tablet). */
  selected?: string | undefined;
  /** The list pane of a tablet: one column of cards, no counts. */
  compact?: boolean | undefined;
  onRetry: () => void;
  onToggle: (venue: string) => void;
  onOpenAccount: (key: string) => void;
  /** Add an account on the venue of a card, or on none (the header's button). */
  onAdd: (venue: string | null) => void;
  onVenue: (venue: string) => void;
  onSelect: (connector: string) => void;
  onAccount: (value: string) => void;
  onValue: (name: string, value: string) => void;
  onSubmitAdd: () => void;
  onCloseAdd: () => void;
  /** A dialog over the center: the sign-in of an account just added. */
  dialog?: ReactNode | undefined;
}

/** The venues of the first load: four brokers and six exchanges (the last answer sets the count after that). */
const SKELETON_VENUES = { stock_brokers: 4, crypto_exchanges: 6 } as const;

function Loading({ slow, compact }: { slow: boolean; compact: boolean }) {
  return (
    <Stack gap={5}>
      {(["stock_brokers", "crypto_exchanges"] as const).map((group) => (
        <Stack key={group} gap={3}>
          <Heading level={2}>{GROUP_LABEL[group]}</Heading>
          <Grid min={compact ? 260 : 320} gap={3}>
            {Array.from({ length: SKELETON_VENUES[group] }, (_, index) => (
              <Card key={index}>
                <Skeleton label={`Loading ${GROUP_LABEL[group].toLowerCase()} venue ${index + 1}`} shape="rows" rows={4} slow={slow && index === 0} />
              </Card>
            ))}
          </Grid>
        </Stack>
      ))}
    </Stack>
  );
}

/** A group of venues under its name and how many are connected; the app's as a section of its grouped look. */
function Group({ group, known, children }: { group: PlacedGroup; known: boolean; children: ReactNode }) {
  const note = <Text size="sm" tone="muted">{known ? `${group.connected} of ${group.venues.length} connected` : plural(group.venues.length, "venue")}</Text>;
  if (useDevice().platform === "app") {
    return (
      <Section label={group.label} note={note}>
        {children}
      </Section>
    );
  }
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={3} align="baseline" wrap>
        <Heading level={2}>{group.label}</Heading>
        {note}
      </Stack>
      {children}
    </Stack>
  );
}

function venueOfAccount(groups: readonly PlacedGroup[], key: string): PlacedCard | undefined {
  return groups.flatMap((group) => group.venues).find((card) => card.accounts.some((account) => account.key === key));
}

export function ConnectorsView(props: ConnectorsViewProps) {
  const { list, accounts, ui, changes = [], selected, compact = false, onRetry } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  if (list.status === "loading") {
    return (
      <Screen title="Accounts" large views>
        <Loading slow={list.slow} compact={compact} />
      </Screen>
    );
  }
  const listFailure = list.data === null ? list.error : null;
  if (listFailure !== null || list.data === null) {
    return (
      <Screen title="Accounts" large views>
        <Notice tone="danger" title="The accounts did not load" action={{ label: "Try again", onPress: onRetry }}>
          {listFailure?.message ?? "The PC did not answer."}
        </Notice>
        <Stack gap={5}>
          {(["stock_brokers", "crypto_exchanges"] as const).map((group) => (
            <Stack key={group} gap={2}>
              <Heading level={2}>{GROUP_LABEL[group]}</Heading>
              <Text size="sm" tone="muted">Its venues are not shown until the PC answers.</Text>
            </Stack>
          ))}
        </Stack>
      </Screen>
    );
  }
  const rows = accounts.data;
  const known = rows !== null;
  const center = buildAccountCenter({ ...list.data, accounts: rows ?? [] });
  const connectedVenues = center.groups.reduce((sum, group) => sum + group.connected, 0);
  const counts = {
    live: rows?.filter((account) => account.status === "live").length ?? 0,
    halted: rows?.filter((account) => account.status === "halted").length ?? 0,
    needs_auth: rows?.filter((account) => account.status === "needs_auth").length ?? 0,
  };
  const changedKeys = changes.map((change) => change.key);
  const aside = pc ? (
    <>
      {list.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(list.fetched_at)} UTC`}</Text> : null}
      <Button icon="plus" variant="primary" label="Add account" popup="dialog" onPress={() => props.onAdd(null)} />
    </>
  ) : undefined;
  return (
    <Screen
      title="Accounts"
      large
      views
      subtitle={known && center.accounts > 0 ? `${plural(center.accounts, "account")} on ${plural(connectedVenues, "venue")}` : undefined}
      aside={compact ? undefined : aside}
    >
      {accounts.error !== null && rows === null ? (
        <Notice tone="danger" title="The accounts did not load" action={{ label: "Try again", onPress: onRetry }}>
          {`${accounts.error.message} The venues are shown without their state.`}
        </Notice>
      ) : null}
      {accounts.stale && accounts.error ? (
        <Notice tone="warning" title="The accounts could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {accounts.error.message}
        </Notice>
      ) : null}
      {known && center.accounts === 0 ? (
        <Notice tone="info" title="No accounts yet" icon="plug">
          Add one on the PC: Accounts, Add account.
        </Notice>
      ) : null}
      {changes.map((change) => {
        const venue = venueOfAccount(center.groups, change.key);
        return (
          <Notice key={`${change.key}-${change.at}`} tone={change.status === "halted" ? "warning" : "info"} title={`${change.key} is now ${STATUS_WORD[change.status]}`}>
            {change.status === "halted"
              ? `New orders on it stop until someone resumes it on the PC. ${venue ? `${venue.name} stays ${venue.state === "connected" ? "Connected" : "Not connected"}. ` : ""}${plural(counts.halted, "account")} halted now.`
              : "Its status changed while you had this page open."}
          </Notice>
        );
      })}
      {compact || !known || center.accounts === 0 ? null : (
        <Grid min={140} gap={3}>
          <Stat label="Accounts" value={formatCount(center.accounts)} note={`on ${plural(connectedVenues, "venue")}`} />
          <Stat label="Trading enabled" value={formatCount(counts.live)} note={counts.live === 1 ? "sends orders" : "send orders"} />
          <Stat label="Halted" value={formatCount(counts.halted)} tone={counts.halted > 0 ? "danger" : "default"} note="orders stopped" />
          <Stat label="Needs sign-in" value={formatCount(counts.needs_auth)} tone={counts.needs_auth > 0 ? "warning" : "default"} note="no session" />
        </Grid>
      )}
      <Stack gap={5}>
        {center.groups.map((group) => (
          <Group key={group.group} group={group} known={known}>
            <Grid min={compact ? 260 : 320} gap={3}>
              {group.venues.map((card) => (
                <VenueCardView
                  key={card.venue}
                  card={card}
                  group={group.group}
                  known={known}
                  canAdd={pc}
                  open={ui.open === card.venue}
                  changed={changedKeys}
                  selected={selected}
                  onToggle={() => props.onToggle(card.venue)}
                  onOpenAccount={props.onOpenAccount}
                  onAdd={() => props.onAdd(card.venue)}
                />
              ))}
            </Grid>
          </Group>
        ))}
      </Stack>
      {ui.add && pc ? (
        <AddAccountDialog
          form={ui.add}
          connectors={list.data.connectors}
          venues={list.data.venues}
          onVenue={props.onVenue}
          onSelect={props.onSelect}
          onAccount={props.onAccount}
          onValue={props.onValue}
          onConfirm={props.onSubmitAdd}
          onClose={props.onCloseAdd}
        />
      ) : null}
      {props.dialog}
    </Screen>
  );
}

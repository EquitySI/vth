import type { ScreenState } from "../../design/contract/common";
import type { AccountHealth, AccountRow, AccountStatus, AccountUnavailable, ConnectorsList, Environment } from "../../design/contract/connectors";
import type { AccountStrategy } from "../../design/contract/strategies";
import {
  Button,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  Grid,
  Heading,
  ListToolbar,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Stat,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type IconName,
  type StatusTone,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatClock, formatCount, plural } from "../shared/format";
import { INSTALL_STEP } from "./venues/addConnection";
import { activeText, pendingText } from "../switch-version/versions";
import { STATUS_WORD, modeWords } from "./badges";
import { unavailableText } from "./RemoveAccount";
import { GROUP_LABEL, buildAccountCenter, type PlacedCard, type PlacedGroup } from "./center";
import type { ConnectorsUi, StatusChange } from "./screen";

// S-18: the account center (Spec 16 section 18.18). A pure view of the two commands it is built from, `connectors list`
// and `connectors accounts`, each its own ScreenState because each can fail alone. Two tables on the list pattern: the
// accounts (a venue, opened, narrows them to its own) and the venues with their state in words and why one is not
// connected. Add account opens the venue's form over the page.

export interface ConnectorsViewProps {
  list: ScreenState<ConnectorsList>;
  accounts: ScreenState<AccountRow[]>;
  ui: ConnectorsUi;
  /** Statuses that changed while the page was open: said in words above the tables and announced. */
  changes?: readonly StatusChange[] | undefined;
  onRetry: () => void;
  onToggle: (venue: string) => void;
  onOpenAccount: (key: string) => void;
  /** The quick actions of an account row: Connect (signs in) and Run health check. The account page opens and starts it. */
  onConnect?: ((key: string) => void) | undefined;
  onHealth?: ((key: string) => void) | undefined;
  /** Remove, offered only on an account that no installed connector serves. */
  onRemove?: ((key: string) => void) | undefined;
  /** Add an account on a venue, or on none (the header's button). */
  onAdd: (venue: string | null) => void;
}

/** One account of the table: its row and the venue it is on. */
interface AccountLine {
  key: string;
  venue: string;
  venueName: string;
  environment: Environment;
  status: AccountStatus;
  strategy: AccountStrategy | null;
  health: AccountHealth;
  /** Why no installed connector serves it; null when one does. */
  unavailable: AccountUnavailable | null;
  /** No session, or the session ended: Connect is offered. */
  connect: boolean;
}

const ACCOUNT_COLUMNS = [
  { id: "key", label: "Account", locked: true },
  { id: "venue", label: "Venue" },
  { id: "mode", label: "Mode" },
  { id: "status", label: "Status" },
  { id: "version", label: "Version" },
  { id: "health", label: "Health" },
];

const HEALTH_WORD: Record<AccountHealth, string> = { ok: "OK", warning: "Warning", unchecked: "Not checked" };
const HEALTH_TONE: Record<AccountHealth, StatusTone> = { ok: "success", warning: "warning", unchecked: "muted" };
const HEALTH_ICON: Record<AccountHealth, IconName> = { ok: "check", warning: "alert", unchecked: "circle" };

const STATUS_TONE: Record<AccountStatus, StatusTone> = { live: "success", ready: "muted", halted: "danger", needs_auth: "warning", unavailable: "warning" };
const STATUS_ICON: Record<AccountStatus, IconName> = { live: "zap", ready: "check", halted: "halt", needs_auth: "lock", unavailable: "alert" };

function versionLine(strategy: AccountStrategy | null): string {
  const pending = pendingText(strategy);
  return `${activeText(strategy)}${strategy?.active?.due ? ", refit due" : ""}${pending ? `, ${pending}` : ""}`;
}

function accountColumns(onOpen: (key: string) => void, changed: readonly string[]): DataColumn<AccountLine>[] {
  return [
    {
      id: "key",
      label: "Account",
      priority: 1,
      minWidth: 200,
      primary: true,
      title: (line) => line.key,
      render: (line, cell) => (
        <CellLink mono tab={cell.tab} label={`Open account ${line.key}`} onPress={() => onOpen(line.key)}>
          {line.key}
        </CellLink>
      ),
    },
    { id: "venue", label: "Venue", priority: 2, width: 150, title: (line) => line.venueName, render: (line) => <CellText>{line.venueName}</CellText> },
    {
      id: "mode",
      label: "Mode",
      priority: 1,
      width: 116,
      title: (line) => modeWords(line.environment),
      render: (line) => <StatusChip label={line.environment === "LIVE" ? "Live" : "Sandbox"} tone={line.environment === "LIVE" ? "warning" : "info"} icon={line.environment === "LIVE" ? "zap" : "flask"} />,
    },
    {
      id: "status",
      label: "Status",
      priority: 1,
      width: 150,
      title: (line) => (changed.includes(line.key) ? "Changed while this page was open" : undefined),
      render: (line, cell) => (
        <StatusChip
          label={STATUS_WORD[line.status]}
          tone={STATUS_TONE[line.status]}
          icon={STATUS_ICON[line.status]}
          reason={line.unavailable ? unavailableText(line.unavailable) : undefined}
          reasonTitle="Why it is not available"
          tab={cell.tab}
        />
      ),
    },
    {
      id: "version",
      label: "Version",
      priority: 3,
      width: 230,
      title: (line) => versionLine(line.strategy),
      render: (line) => <CellText mono={line.strategy?.active != null} tone={line.strategy?.active ? undefined : "muted"}>{versionLine(line.strategy)}</CellText>,
    },
    {
      id: "health",
      label: "Health",
      priority: 3,
      width: 140,
      title: (line) => `Health check: ${HEALTH_WORD[line.health]}`,
      render: (line) => <StatusChip label={HEALTH_WORD[line.health]} tone={HEALTH_TONE[line.health]} icon={HEALTH_ICON[line.health]} />,
    },
  ];
}

const VENUE_REASON: Record<NonNullable<PlacedCard["reason"]>, string> = {
  planned: "Planned: not built yet",
  needs_auth: "Sign in again",
  not_installed: "Not installed",
  no_account: "No account yet",
};

const VENUE_COLUMNS = [
  { id: "name", label: "Venue", locked: true },
  { id: "group", label: "Group" },
  { id: "region", label: "Region" },
  { id: "state", label: "State" },
  { id: "why", label: "Why" },
  { id: "accounts", label: "Accounts" },
];

/** What brings a venue that is not installed here, in the PC's words when it gave them. */
const installStep = (card: PlacedCard): string => card.live.install ?? card.sandbox?.install ?? INSTALL_STEP;

function venueColumns(groupOf: (venue: string) => string, onOpen: (venue: string) => void, open: string | null): DataColumn<PlacedCard>[] {
  return [
    {
      id: "name",
      label: "Venue",
      priority: 1,
      minWidth: 170,
      primary: true,
      title: (card) => `${card.name}, ${card.region}`,
      render: (card, cell) => (
        <CellLink tab={cell.tab} label={open === card.venue ? `Show every account, not only ${card.name}` : `Show the accounts of ${card.name}`} onPress={() => onOpen(card.venue)}>
          {card.name}
        </CellLink>
      ),
    },
    { id: "group", label: "Group", priority: 3, width: 150, render: (card) => <CellText tone="muted">{groupOf(card.venue)}</CellText> },
    { id: "region", label: "Region", priority: 2, width: 140, title: (card) => card.region, render: (card) => <CellText tone="muted">{card.region}</CellText> },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 150,
      render: (card) => <StatusChip label={card.state === "connected" ? "Connected" : "Not connected"} tone={card.state === "connected" ? "success" : "muted"} icon={card.state === "connected" ? "check" : "plug"} />,
    },
    {
      id: "why",
      label: "Why",
      priority: 2,
      minWidth: 170,
      title: (card) => (card.reason === "not_installed" ? installStep(card) : undefined),
      render: (card) => <CellText tone="muted">{card.reason ? VENUE_REASON[card.reason] : ""}</CellText>,
    },
    { id: "accounts", label: "Accounts", align: "end", priority: 1, width: 90, render: (card) => <CellText number>{formatCount(card.accounts.length)}</CellText> },
  ];
}

function venueOfAccount(groups: readonly PlacedGroup[], key: string): PlacedCard | undefined {
  return groups.flatMap((group) => group.venues).find((card) => card.accounts.some((account) => account.key === key));
}

export function ConnectorsView(props: ConnectorsViewProps) {
  const { list, accounts, ui, changes = [], onRetry } = props;
  const accountChoice = useColumnChoice("connectors-accounts");
  const venueChoice = useColumnChoice("connectors-venues");
  const now = useNow();
  if (list.status === "loading") {
    return (
      <Screen title="Accounts" large views>
        <Skeleton label="Loading the accounts" shape="table" rows={6} slow={list.slow} />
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
        <Text size="sm" tone="muted">Its venues are not shown until the PC answers.</Text>
      </Screen>
    );
  }
  const rows = accounts.data;
  const known = rows !== null;
  const center = buildAccountCenter({ ...list.data, accounts: rows ?? [] });
  const cards = center.groups.flatMap((group) => group.venues);
  const groupOf = (venue: string) => GROUP_LABEL[center.groups.find((group) => group.venues.some((card) => card.venue === venue))?.group ?? "stock_brokers"];
  const connectedVenues = center.groups.reduce((sum, group) => sum + group.connected, 0);
  const counts = {
    live: rows?.filter((account) => account.status === "live").length ?? 0,
    halted: rows?.filter((account) => account.status === "halted").length ?? 0,
    needs_auth: rows?.filter((account) => account.status === "needs_auth").length ?? 0,
  };
  const changedKeys = changes.map((change) => change.key);
  const rowOf = new Map((rows ?? []).map((row) => [row.key, row]));
  const lines: AccountLine[] = cards.flatMap((card) =>
    card.accounts.map((account) => {
      const expires = rowOf.get(account.key)?.session.expires_at ?? null;
      const unavailable = rowOf.get(account.key)?.unavailable ?? null;
      return {
        key: account.key,
        venue: card.venue,
        venueName: card.name,
        environment: account.environment,
        status: account.status,
        strategy: account.strategy,
        health: rowOf.get(account.key)?.health ?? "unchecked",
        unavailable,
        connect: unavailable === null && (account.status === "needs_auth" || (expires !== null && Date.parse(expires) <= now.getTime())),
      };
    }),
  );
  const shown = ui.open === null ? lines : lines.filter((line) => line.venue === ui.open);
  const aside = (
    <>
      {list.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(list.fetched_at)} UTC`}</Text> : null}
      <Button icon="plus" variant="primary" label="Add account" onPress={() => props.onAdd(null)} />
    </>
  );
  const noAccounts = (
    <EmptyState icon="plug" title="No accounts yet" action={{ label: "Add account", onPress: () => props.onAdd(null), variant: "secondary" }}>
      <Text tone="muted">Connect a broker or an exchange. Every venue below is Not connected until an account is added.</Text>
    </EmptyState>
  );
  return (
    <Screen
      title="Accounts"
      large
      views
      subtitle={known && center.accounts > 0 ? `${plural(center.accounts, "account")} on ${plural(connectedVenues, "venue")}` : undefined}
      aside={aside}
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
      {!known || center.accounts === 0 ? null : (
        <Grid min={140} gap={3}>
          <Stat label="Accounts" value={formatCount(center.accounts)} note={`on ${plural(connectedVenues, "venue")}`} />
          <Stat label="Trading enabled" value={formatCount(counts.live)} note={counts.live === 1 ? "sends orders" : "send orders"} />
          <Stat label="Halted" value={formatCount(counts.halted)} tone={counts.halted > 0 ? "danger" : "default"} note="orders stopped" />
          <Stat label="Needs sign-in" value={formatCount(counts.needs_auth)} tone={counts.needs_auth > 0 ? "warning" : "default"} note="no session" />
        </Grid>
      )}
      <Stack gap={2}>
        <Heading level={2}>Accounts</Heading>
        <ListToolbar
          label="Filter the accounts"
          filters={{
            fields: [{ id: "venue", label: "Venue", options: cards.filter((card) => card.accounts.length > 0).map((card) => ({ value: card.venue, label: card.name })), values: ui.open === null ? [] : [ui.open] }],
            onChange: (_field, values) => {
              const next = values.find((value) => value !== ui.open) ?? null;
              if (next !== null) {
                props.onToggle(next);
              } else if (ui.open !== null) {
                props.onToggle(ui.open);
              }
            },
            onClear: () => {
              if (ui.open !== null) {
                props.onToggle(ui.open);
              }
            },
          }}
          count={known ? (ui.open === null ? plural(lines.length, "account") : `${shown.length} of ${plural(lines.length, "account")}`) : undefined}
          columns={{
            items: ACCOUNT_COLUMNS,
            visible: accountChoice.wanted ?? ACCOUNT_COLUMNS.map((column) => column.id),
            noRoom: accountChoice.noRoom,
            onToggle: (id) => accountChoice.toggle(id, ACCOUNT_COLUMNS.map((column) => column.id)),
            onReset: accountChoice.reset,
          }}
        />
        <DataTable
          label="Accounts"
          columns={accountColumns(props.onOpenAccount, changedKeys)}
          rows={known ? shown : []}
          rowKey={(line) => line.key}
          choice={accountChoice}
          loading={accounts.status === "loading"}
          slow={accounts.slow}
          empty={known ? noAccounts : <Text tone="muted">Nothing was read yet.</Text>}
          onOpen={(line) => props.onOpenAccount(line.key)}
          openLabel={(line) => `Open account ${line.key}`}
          fresh={(line) => changedKeys.includes(line.key)}
          rowMenu={(line) => [
            {
              id: "verbs",
              items: [
                ...(line.connect && props.onConnect ? [{ id: "connect", label: "Connect", icon: "plug" as const }] : []),
                ...(line.unavailable === null && props.onHealth ? [{ id: "health", label: "Run health check", icon: "refresh" as const }] : []),
                { id: "venue", label: ui.open === line.venue ? "Show every venue" : `Show only ${line.venueName}`, icon: "filter" as const },
                ...(line.unavailable && props.onRemove ? [{ id: "remove", label: "Remove", icon: "trash" as const, danger: true }] : []),
              ],
            },
          ]}
          onRowAction={(line, action) => {
            const verbs: Record<string, ((key: string) => void) | undefined> = { connect: props.onConnect, health: props.onHealth, remove: props.onRemove };
            if (action in verbs) {
              verbs[action]?.(line.key);
            } else {
              props.onToggle(line.venue);
            }
          }}
          copyId={(line) => line.key}
          footer={{ total: shown.length, noun: "accounts" }}
        />
      </Stack>
      <Stack gap={2}>
        <Heading level={2}>Venues</Heading>
        <ListToolbar
          label="The venues"
          count={`${connectedVenues} of ${cards.length} connected`}
          columns={{
            items: VENUE_COLUMNS,
            visible: venueChoice.wanted ?? VENUE_COLUMNS.map((column) => column.id),
            noRoom: venueChoice.noRoom,
            onToggle: (id) => venueChoice.toggle(id, VENUE_COLUMNS.map((column) => column.id)),
            onReset: venueChoice.reset,
          }}
        />
        <DataTable
          label="Venues"
          columns={venueColumns(groupOf, props.onToggle, ui.open)}
          rows={cards}
          rowKey={(card) => card.venue}
          choice={venueChoice}
          current={ui.open}
          onOpen={(card) => props.onToggle(card.venue)}
          openLabel={(card) => (ui.open === card.venue ? `Show every account, not only ${card.name}` : `Show the accounts of ${card.name}`)}
          rowMenu={(card) => [
            {
              id: "verbs",
              items: [
                ...(card.accounts.length > 0 ? [{ id: "accounts", label: ui.open === card.venue ? "Show every account" : "Show its accounts", icon: "filter" as const }] : []),
                ...(card.reason !== "planned" && card.reason !== "not_installed" ? [{ id: "add", label: "Add account", icon: "plus" as const }] : []),
              ],
            },
          ]}
          onRowAction={(card, action) => (action === "add" ? props.onAdd(card.venue) : props.onToggle(card.venue))}
          footer={{ total: cards.length, noun: "venues" }}
        />
      </Stack>
    </Screen>
  );
}

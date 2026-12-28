import type { ReactNode } from "react";
import type { ScreenState } from "../../../design/contract/common";
import {
  Badge,
  Button,
  CellButton,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  ListToolbar,
  Notice,
  OwnerBadge,
  Screen,
  Skeleton,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type IconName,
  type StatusTone,
} from "../../../design/primitives";
import { formatCount, plural } from "../../shared/format";
import type { ConnectorVenue, VenueKind, VenueReadiness, VenueSource } from "./api";
import { canAdd } from "./addConnection";
import { ConnectorsSwitch, type ConnectorsPart } from "./ConnectorsSwitch";
import { firstMissing, KIND_WORD, notInCatalog, SOURCE_WORD, STATUS_WORD, sortedBy, visibleVenues, type VenueChange, type VenueSortKey, type VenuesUi } from "./venues";

// Connectors, the part that lists the venues: who offers each connector (official, or a community one from an installed
// plugin), what it trades, how many connections are on it, whether it is ready, and the action that adds a connection or
// installs the package it needs. The Add connection dialog is drawn over it (`dialog`).

export interface ConnectorVenuesViewProps {
  venues: ScreenState<ConnectorVenue[]>;
  /** What changed while the page was open: a line above the list, and the row is tinted. */
  changes?: readonly VenueChange[] | undefined;
  ui: VenuesUi;
  onUi: (ui: VenuesUi) => void;
  onPart: (part: ConnectorsPart) => void;
  onRetry: () => void;
  /** Add a connection on a venue, or on none (the header's button). */
  onAdd: (venue: string | null) => void;
  /** Install the package of a venue: the plugin manager opens. */
  onInstall: (venue: ConnectorVenue | null, plugin?: string | null) => void;
  /** The Add connection dialog, when the address asks for it. */
  dialog?: ReactNode | undefined;
  /** The connector plugins to install in place, under the table (UX11-19). */
  plugins?: ReactNode | undefined;
}

const COLUMNS = [
  { id: "name", label: "Venue", locked: true },
  { id: "kind", label: "Kind" },
  { id: "source", label: "Source" },
  { id: "accounts", label: "Connections" },
  { id: "status", label: "Status" },
  { id: "action", label: "Action", locked: true },
];

const STATUS_TONE: Record<VenueReadiness, StatusTone> = { ready: "success", not_installed: "warning", needs_setup: "warning", not_loaded: "danger" };
const STATUS_ICON: Record<VenueReadiness, IconName> = { ready: "check", not_installed: "download", needs_setup: "settings", not_loaded: "alert" };

/** Nothing to install here: the catalog has no plugin for it, or its plugin is installed and is not loaded. */
const toManager = (venue: ConnectorVenue): boolean => notInCatalog(venue) || venue.readiness === "not_loaded" || venue.restart === true;

/** What a press on a venue does, in words. */
const openWords = (venue: ConnectorVenue): string =>
  canAdd(venue) ? `Add a connection to ${venue.name}` : toManager(venue) ? "Open the plugin manager" : `Install the package of ${venue.name}`;

const opener = (props: ConnectorVenuesViewProps) => (venue: ConnectorVenue) => (canAdd(venue) ? props.onAdd(venue.id) : props.onInstall(toManager(venue) ? null : venue));

function columnsOf(props: ConnectorVenuesViewProps, changed: readonly string[]): DataColumn<ConnectorVenue>[] {
  const openOf = opener(props);
  return [
    {
      id: "name",
      label: "Venue",
      priority: 1,
      minWidth: 190,
      primary: true,
      sortable: true,
      title: (venue) => (venue.region ? `${venue.name}, ${venue.region}` : venue.name),
      render: (venue, cell) => (
        <CellLink tab={cell.tab} label={openWords(venue)} onPress={() => openOf(venue)}>
          {venue.name}
        </CellLink>
      ),
    },
    { id: "kind", label: "Kind", priority: 2, width: 170, sortable: true, render: (venue) => <CellText tone="muted">{KIND_WORD[venue.kind]}</CellText> },
    {
      id: "source",
      label: "Source",
      priority: 1,
      width: 190,
      title: (venue) => (venue.plugin ? `Made by ${venue.plugin}` : "Made by EquitySI"),
      render: (venue) => (
        <CellLine>
          <OwnerBadge tier={venue.source} />
          {venue.plugin ? <CellText tone="muted">{venue.plugin}</CellText> : null}
        </CellLine>
      ),
    },
    { id: "accounts", label: "Connections", align: "end", priority: 1, width: 110, sortable: true, render: (venue) => <CellText number>{formatCount(venue.accounts)}</CellText> },
    {
      id: "status",
      label: "Status",
      priority: 1,
      width: 200,
      sortable: true,
      title: (venue) => (changed.includes(venue.id) ? "Changed while this page was open" : undefined),
      render: (venue, cell) => (
        <CellLine>
          <StatusChip
            label={STATUS_WORD[venue.readiness]}
            tone={STATUS_TONE[venue.readiness]}
            icon={STATUS_ICON[venue.readiness]}
            reason={venue.detail ?? undefined}
            reasonTitle={venue.readiness === "not_loaded" ? "Why it could not be loaded" : venue.readiness === "not_installed" ? "What is missing" : "What to do"}
            tab={cell.tab}
          />
          {venue.readsOnly.length > 0 ? <Badge label="Read only" tone="muted" icon="lock" /> : null}
        </CellLine>
      ),
    },
    {
      id: "action",
      label: "Action",
      priority: 1,
      minWidth: 220,
      render: (venue, cell) => {
        const missing = firstMissing(venue);
        const install = <CellButton label="Install" context={venue.name} icon="download" tab={cell.tab} onPress={() => props.onInstall(venue, missing?.plugin)} />;
        if (canAdd(venue)) {
          return (
            <CellLine>
              <CellButton label="Add connection" context={venue.name} icon="plus" tab={cell.tab} onPress={() => props.onAdd(venue.id)} />
              {missing ? install : null}
            </CellLine>
          );
        }
        if (venue.readiness === "not_loaded") {
          return (
            <CellLine>
              <CellButton label="Open the plugin manager" context={venue.name} icon="plug" tab={cell.tab} onPress={() => props.onInstall(null)} />
            </CellLine>
          );
        }
        if (venue.restart) {
          return <CellText tone="muted">Installed, restart needed</CellText>;
        }
        return (
          <CellLine>
            <CellText tone="muted">{notInCatalog(venue) ? "Not in the catalog yet" : "Install the package first"}</CellText>
            {notInCatalog(venue) ? null : install}
          </CellLine>
        );
      },
    },
  ];
}

const FILTER_OF = <T extends string>(words: Record<T, string>, order: readonly T[]) => order.map((value) => ({ value, label: words[value] }));
const SUBTITLE = "Venues, official and community";

export function ConnectorVenuesView(props: ConnectorVenuesViewProps) {
  const { venues, ui, onUi, changes = [] } = props;
  const changed = changes.map((change) => change.id);
  const choice = useColumnChoice("connector-venues");
  const aside = (
    <>
      <ConnectorsSwitch part="venues" onPart={props.onPart} />
      <Button icon="plus" variant="primary" label="Add connection" popup="dialog" onPress={() => props.onAdd(null)} />
    </>
  );
  if (venues.data === null) {
    return (
      <Screen title="Connectors" subtitle={SUBTITLE} aside={aside}>
        {venues.status === "error" ? (
          <Notice tone="danger" title="The venues did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {venues.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Skeleton label="Loading the venues" shape="table" rows={7} slow={venues.slow} />
        )}
        {props.dialog}
      </Screen>
    );
  }
  const all = venues.data;
  const shown = visibleVenues(all, ui);
  const connections = all.reduce((sum, venue) => sum + venue.accounts, 0);
  const filtering = ui.query.trim() !== "" || ui.source.length + ui.status.length + ui.kind.length > 0;
  const none = (
    <EmptyState icon="plug" title="No venue matches" action={{ label: "Clear the filters", onPress: () => onUi({ ...ui, query: "", source: [], status: [], kind: [] }), variant: "secondary" }}>
      <Text tone="muted">Change the search or the filters to see the venues again.</Text>
    </EmptyState>
  );
  const noConnectors = (
    <EmptyState icon="plug" title="No connector installed" action={{ label: "Open the plugin manager", onPress: () => props.onInstall(null), variant: "secondary" }}>
      <Text tone="muted">A connector is a package or a plugin that knows how to sign in to a broker or an exchange. Install one to add a connection.</Text>
    </EmptyState>
  );
  return (
    <Screen title="Connectors" subtitle={all.length === 0 ? SUBTITLE : `${plural(all.length, "venue")}, ${plural(connections, "connection")}`} aside={aside}>
      {venues.stale && venues.error ? (
        <Notice tone="warning" title="The venues could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {venues.error.message}
        </Notice>
      ) : null}
      {changes.map((change) => (
        <Notice key={change.id} tone="info" title={`${change.name} is now ${STATUS_WORD[change.readiness]}`}>
          {change.installed ? "Its package installed while this page was open. You can add a connection to it." : "It changed while this page was open."}
        </Notice>
      ))}
      <Stack gap={2}>
        <ListToolbar
          label="The venues"
          search={{ label: "Search the venues", placeholder: "Search by name", value: ui.query, onChange: (query) => onUi({ ...ui, query }) }}
          filters={{
            fields: [
              { id: "source", label: "Source", multi: true, options: FILTER_OF<VenueSource>(SOURCE_WORD, ["official", "community"]), values: ui.source },
              { id: "status", label: "Status", multi: true, options: FILTER_OF<VenueReadiness>(STATUS_WORD, ["ready", "needs_setup", "not_installed", "not_loaded"]), values: ui.status },
              { id: "kind", label: "Kind", multi: true, options: FILTER_OF<VenueKind>(KIND_WORD, ["stock", "crypto_spot", "test"]), values: ui.kind },
            ],
            onChange: (field, values) => {
              if (field === "source") {
                onUi({ ...ui, source: values.filter((value): value is VenueSource => value in SOURCE_WORD) });
              } else if (field === "status") {
                onUi({ ...ui, status: values.filter((value): value is VenueReadiness => value in STATUS_WORD) });
              } else {
                onUi({ ...ui, kind: values.filter((value): value is VenueKind => value in KIND_WORD) });
              }
            },
            onClear: () => onUi({ ...ui, source: [], status: [], kind: [] }),
          }}
          count={filtering ? `${shown.length} of ${plural(all.length, "venue")}` : plural(all.length, "venue")}
          columns={{
            items: COLUMNS,
            visible: choice.wanted ?? COLUMNS.map((column) => column.id),
            noRoom: choice.noRoom,
            onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)),
            onReset: choice.reset,
          }}
        />
        <DataTable
          label="Venues"
          columns={columnsOf(props, changed)}
          fresh={(venue) => changed.includes(venue.id)}
          rows={shown}
          rowKey={(venue) => venue.id}
          choice={choice}
          sort={{ key: ui.sort.key, asc: ui.sort.asc, onSort: (key) => onUi(sortedBy(ui, key as VenueSortKey)) }}
          empty={all.length === 0 ? noConnectors : none}
          onOpen={opener(props)}
          openLabel={openWords}
          copyId={(venue) => venue.id}
          footer={{ total: shown.length, noun: "venues" }}
        />
        {props.plugins}
      </Stack>
      {props.dialog}
    </Screen>
  );
}

import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ProfileRow, ProfilesContent } from "../../design/contract/profiles";
import {
  Button,
  Card,
  EmptyState,
  Grid,
  ListDetail,
  ListToolbar,
  Notice,
  RowList,
  Screen,
  Select,
  Skeleton,
  SplitPanel,
  Stack,
  Text,
  ToolbarSearch,
  useColumnChoice,
  useDevice,
  type ColumnChoice,
  type RowItem,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { profileBadges } from "./badges";
import { CompareSheet } from "./CompareSheet";
import { formatBps, problemCount } from "./format";
import {
  COMPARE_LIMIT,
  KIND_WORDS,
  PAGE_SIZE,
  PAGE_SIZES,
  SOURCE_WORDS,
  comparedRows,
  counts,
  isKind,
  isSource,
  listedProfiles,
  openedRow,
  panelOf,
  sortBy,
  sourceOf,
  togglePick,
  type ProfilesAddress,
  type ValidatorState,
} from "./model";
import { ProfileSheet } from "./ProfileSheet";
import { PROFILE_COLUMNS, ProfileTable } from "./ProfileTable";
import { Validator } from "./Validator";
import { GENERAL_LIMITS } from "./words";

// S-16: which rules will my backtest use, and how do they differ (Spec 16 section 18.16). On the PC every profile
// is one line of a table, the rules of the open one sit beside it, and ticking two or three puts them side by
// side. The tablet has the list with the rules beside it, the phone the list and then the rules as their own view;
// both read only. A pure view: what the person chose arrives as `address` and leaves through `onAddress`.

export interface ProfilesViewProps {
  state: ScreenState<ProfilesContent>;
  address: ProfilesAddress;
  /** What is typed in the search; the address takes it with the next change. */
  search: string;
  /** How many rows of the app's list are drawn. */
  shown: number;
  /** The page of the PC's table, from 1, and how many rows a page has. */
  page: number;
  size: number;
  /** The Check a profile file dialog is open. */
  validatorOpen: boolean;
  validator: ValidatorState;
  onAddress: (address: ProfilesAddress) => void;
  onSearch: (text: string) => void;
  onMore: () => void;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  onBacktest: (id: string) => void;
  /** Open the plugin a community profile came from. */
  onPlugin?: ((plugin: string) => void) | undefined;
  onCheck: () => void;
  onCloseValidator: () => void;
  onText: (text: string) => void;
  onValidate: () => void;
  onRetry: () => void;
  /** The profile plugins to install in place, under the list (UX11-19). */
  plugins?: ReactNode | undefined;
}

const SOURCE_OPTIONS = [
  { value: "all", label: "All sources" },
  { value: "official", label: SOURCE_WORDS.official },
  { value: "community", label: SOURCE_WORDS.community },
];

const SOURCE_TIERS = ["official", "community"] as const;

const KIND_OPTIONS = [
  { value: "all", label: "All" },
  { value: "spot", label: KIND_WORDS.spot },
  { value: "stock", label: KIND_WORDS.stock },
  { value: "future", label: KIND_WORDS.future },
];

export function ProfilesView(props: ProfilesViewProps) {
  const { state } = props;
  const columns = useColumnChoice("profiles");
  const { platform, widthClass } = useDevice();
  const now = useNow();
  const data = state.data;

  if (state.status === "loading") {
    return (
      <Screen title="Profiles" subtitle="Loading the profiles">
        <SplitPanel
          main={
            platform === "app" ? (
              <Stack gap={2}>
                <Skeleton label="Loading the filters" shape="rows" rows={1} />
                <Skeleton label="Loading the profiles" shape="table" rows={8} slow={state.slow} />
              </Stack>
            ) : (
              <Stack gap={2}>
                <ListToolbar label="Search and filter the profiles" search={{ label: "Search profiles", placeholder: "Search id, description or currency", value: props.search, onChange: props.onSearch }} />
                <ProfileTable
                  rows={[]}
                  address={props.address}
                  current={null}
                  choice={columns}
                  onOpen={() => undefined}
                  onPick={() => undefined}
                  onSort={() => undefined}
                  onClearPicks={() => undefined}
                  onRowAction={() => undefined}
                  loading
                  slow={state.slow}
                />
              </Stack>
            )
          }
          side={platform === "app" && widthClass === "phone" ? null : <Skeleton label="Loading the open profile" shape="detail" />}
        />
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen title="Profiles">
        <Notice tone="danger" title="The profiles did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }

  const stale =
    state.stale && state.error ? (
      <Notice tone="warning" title="The profiles could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
        {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
      </Notice>
    ) : null;
  const total = counts(data.items);
  const invalid = total.invalid > 0 ? `, ${total.invalid} ${total.invalid === 1 ? "does" : "do"} not load` : "";
  const tiers = {
    official: data.items.filter((row) => sourceOf(row).tier === "official").length,
    community: data.items.filter((row) => sourceOf(row).tier === "community").length,
  };
  const subtitle = `${formatCount(total.builtin)} built-in, ${formatCount(total.custom)} custom${invalid}. ${formatCount(tiers.official)} Official, ${formatCount(tiers.community)} Community. Updated ${formatAgo(state.fetched_at, now)}.`;

  if (platform === "app") {
    return <AppProfiles {...props} items={data.items} subtitle={subtitle} stale={stale} />;
  }

  const address = { ...props.address, q: props.search };
  const matches = listedProfiles(data.items, address);
  const pages = Math.max(1, Math.ceil(matches.length / props.size));
  const page = Math.min(props.page, pages);
  const visible = matches.slice((page - 1) * props.size, page * props.size);
  const panel = panelOf(data.items, matches, address);
  const picked = comparedRows(data.items, address.compare).length;
  return (
    <Screen title="Profiles" subtitle={subtitle}>
      {stale}
      <SplitPanel
        wide={panel?.kind === "compare"}
        main={
          <Stack gap={2}>
            <ProfilesToolbar
              {...props}
              columns={columns}
              matching={matches.length}
              total={data.items.length}
              picked={picked}
              compareOpen={panel?.kind === "compare"}
              tiers={tiers}
            />
            <ProfileTable
              rows={visible}
              address={address}
              current={panel?.kind === "sheet" ? panel.row.id : null}
              choice={columns}
              onOpen={(id) => props.onAddress({ ...address, profile: id })}
              onPick={(id) => props.onAddress(togglePick(address, id))}
              onSort={(key) => props.onAddress(sortBy(address, key))}
              onClearPicks={() => props.onAddress({ ...address, compare: [] })}
              empty={<NoMatch {...props} total={data.items.length} />}
              footer={
                matches.length > 0
                  ? { page, pageSize: props.size, pageSizes: PAGE_SIZES, total: matches.length, onPage: props.onPage, onPageSize: props.onPageSize }
                  : undefined
              }
              onRowAction={(row, action) => {
                if (action === "backtest") {
                  props.onBacktest(row.id);
                } else {
                  props.onAddress(togglePick(address, row.id));
                }
              }}
            />
            <LeftOut />
          </Stack>
        }
        side={
          panel?.kind === "compare" ? (
            <CompareSheet
              rows={panel.rows}
              onOpen={(id) => props.onAddress({ ...address, profile: id })}
              onClear={() => props.onAddress({ ...address, compare: [] })}
            />
          ) : panel ? (
            <ProfileSheet
              key={panel.row.id}
              row={panel.row}
              heading
              readOnly={false}
              onBacktest={props.onBacktest}
              onCheck={props.onCheck}
              onPlugin={props.onPlugin}
            />
          ) : null
        }
      />
      {props.plugins}
      {props.validatorOpen ? (
        <Validator validator={props.validator} onText={props.onText} onValidate={props.onValidate} onClose={props.onCloseValidator} />
      ) : null}
    </Screen>
  );
}

function ProfilesToolbar(
  props: ProfilesViewProps & {
    columns: ColumnChoice;
    matching: number;
    total: number;
    picked: number;
    compareOpen: boolean;
    tiers: Record<(typeof SOURCE_TIERS)[number], number>;
  },
) {
  const { address, search, picked, columns } = props;
  const filtered = search.trim() !== "" || address.kind !== "all" || address.source !== "all";
  return (
    <ListToolbar
      label="Search and filter the profiles"
      search={{ label: "Search profiles", placeholder: "Search id, description or currency", value: search, onChange: props.onSearch }}
      filters={{
        fields: [
          { id: "kind", label: "Kind", options: KIND_OPTIONS.filter((option) => option.value !== "all"), values: address.kind === "all" ? [] : [address.kind] },
          {
            id: "source",
            label: "Source",
            options: SOURCE_TIERS.map((tier) => ({ value: tier, label: `${SOURCE_WORDS[tier]} (${props.tiers[tier]})` })),
            values: address.source === "all" ? [] : [address.source],
          },
        ],
        // One value at a time: the newest one ticked.
        onChange: (field, values) => {
          const value = values[values.length - 1] ?? "all";
          if (field === "source" && isSource(value)) {
            props.onAddress({ ...address, q: search, source: value });
          } else if (field === "kind" && isKind(value)) {
            props.onAddress({ ...address, q: search, kind: value });
          }
        },
        onClear: () => {
          props.onSearch("");
          props.onAddress({ ...address, q: "", kind: "all", source: "all" });
        },
      }}
      count={filtered ? `${formatCount(props.matching)} of ${formatCount(props.total)}` : plural(props.total, "profile")}
      columns={{
        items: PROFILE_COLUMNS,
        visible: columns.wanted ?? PROFILE_COLUMNS.map((column) => column.id),
        noRoom: columns.noRoom,
        onToggle: (id) => columns.toggle(id, PROFILE_COLUMNS.map((column) => column.id)),
        onReset: columns.reset,
      }}
      selection={
        picked > 0
          ? {
              count: picked,
              note: pickWords(picked),
              actions:
                !props.compareOpen && picked >= 2
                  ? [{ id: "diff", label: "Show differences", icon: "merge", onPress: () => props.onAddress({ ...address, profile: null }) }]
                  : [],
              onClear: () => props.onAddress({ ...address, compare: [] }),
            }
          : undefined
      }
    />
  );
}

/** What the selection bar adds to its count: nothing when two are picked, the count already says it. */
function pickWords(picked: number): string | undefined {
  if (picked === 1) {
    return "Tick one more to compare.";
  }
  return picked >= COMPARE_LIMIT ? `That is the most Compare takes (${COMPARE_LIMIT}).` : undefined;
}

function Filters({ address, search, onSearch, onAddress }: ProfilesViewProps) {
  const { platform } = useDevice();
  return (
    <>
      <ToolbarSearch label="Search profiles" value={search} placeholder={platform === "app" ? "Search" : "Id, description, currency"} onChange={onSearch} />
      <Select
        inline
        label="Kind"
        value={address.kind}
        options={KIND_OPTIONS}
        onChange={(value) => {
          if (isKind(value)) {
            onAddress({ ...address, q: search, kind: value });
          }
        }}
      />
      <Select
        inline
        label="Source"
        value={address.source}
        options={SOURCE_OPTIONS}
        onChange={(value) => {
          if (isSource(value)) {
            onAddress({ ...address, q: search, source: value });
          }
        }}
      />
    </>
  );
}

function NoMatch({ address, search, onAddress, onSearch, total }: ProfilesViewProps & { total: number }) {
  const words = [
    search.trim() ? `"${search.trim()}"` : "",
    address.kind === "all" ? "" : `kind ${KIND_WORDS[address.kind]}`,
    address.source === "all" ? "" : `source ${SOURCE_WORDS[address.source]}`,
  ]
    .filter(Boolean)
    .join(" and ");
  return (
    <EmptyState
      icon="search"
      title="No profile matches"
      action={{
        label: "Clear filters",
        variant: "secondary",
        onPress: () => {
          onSearch("");
          onAddress({ ...address, q: "", kind: "all", source: "all" });
        },
      }}
    >
      <Text tone="muted">{`None of the ${plural(total, "profile")} matches ${words}.`}</Text>
    </EmptyState>
  );
}

function More({ matches, visible, onMore }: { matches: number; visible: number; onMore: () => void }) {
  const hidden = matches - visible;
  if (hidden <= 0) {
    return null;
  }
  return (
    <Stack direction="row" gap={3} align="center" justify="center" wrap>
      <Text size="sm" tone="muted">{`Showing ${formatCount(visible)} of ${formatCount(matches)} profiles`}</Text>
      <Button label={`Show ${formatCount(Math.min(hidden, PAGE_SIZE))} more`} variant="secondary" size="sm" onPress={onMore} />
    </Stack>
  );
}

/** What no profile models, said once under the list instead of in every sheet. */
function LeftOut() {
  return (
    <Card title="Every backtest also leaves out" padding={3}>
      <Grid min={320} gap={2}>
        {GENERAL_LIMITS.map((line) => (
          <Text key={line} size="sm" tone="muted">
            {line}
          </Text>
        ))}
      </Grid>
    </Card>
  );
}

function rowOf(row: ProfileRow, onOpen: (id: string) => void): RowItem {
  const p = row.valid ? row.profile : null;
  return {
    id: row.id,
    primary: (
      <Text variant="mono" weight="medium">
        {row.id}
      </Text>
    ),
    secondary: (
      <Text size="sm" tone="muted">
        {p ? `${KIND_WORDS[row.kind]}, ${p.currency}, fee ${formatBps(p.taker_fee_bps)}` : `The file does not load: ${problemCount(row)}`}
      </Text>
    ),
    trailing: profileBadges(row),
    onPress: () => onOpen(row.id),
    openLabel: `Open the rules of ${row.id}`,
  };
}

/** The tablet: the list with the rules beside it. The phone: the list, then the rules with a way back. */
function AppProfiles(props: ProfilesViewProps & { items: ProfileRow[]; subtitle: string; stale: ReactNode }) {
  const { items, search, shown, onAddress } = props;
  const { widthClass } = useDevice();
  const phone = widthClass === "phone";
  const address = { ...props.address, q: search };
  const matches = listedProfiles(items, address);
  const visible = matches.slice(0, shown);
  const asked = items.find((item) => item.id === address.profile) ?? null;
  const open = openedRow(items, address, phone ? "phone" : "tablet");

  const sheet = open ? (
    <ProfileSheet
      key={open.id}
      row={open}
      heading={!phone}
      readOnly
      onBacktest={props.onBacktest}
      onCheck={props.onCheck}
    />
  ) : null;

  if (phone && asked) {
    return (
      <Screen title={asked.id} back={{ label: "Profiles", onPress: () => onAddress({ ...address, profile: null }) }}>
        {props.stale}
        {sheet}
      </Screen>
    );
  }

  const list = (
    <Stack gap={2}>
      <Stack direction="row" gap={2} wrap align="center">
        <Filters {...props} />
      </Stack>
      {matches.length === 0 ? (
        <NoMatch {...props} total={items.length} />
      ) : (
        <RowList label="Profiles" items={visible.map((row) => rowOf(row, (id) => onAddress({ ...address, profile: id })))} />
      )}
      <More matches={matches.length} visible={visible.length} onMore={props.onMore} />
      <Text size="sm" tone="muted">
        Compare profiles and start a backtest on the PC.
      </Text>
    </Stack>
  );
  return (
    <Screen title="Profiles" subtitle={props.subtitle}>
      {props.stale}
      <ListDetail widthClass={widthClass} list={list} detail={phone ? undefined : sheet} />
    </Screen>
  );
}

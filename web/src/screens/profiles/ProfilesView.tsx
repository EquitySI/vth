import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ProfileRow, ProfilesContent } from "../../design/contract/profiles";
import {
  Button,
  Card,
  EmptyState,
  Grid,
  ListDetail,
  Notice,
  RowList,
  Screen,
  Select,
  Skeleton,
  SplitPanel,
  Stack,
  Text,
  ToolbarSearch,
  Toolbar,
  useDevice,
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
  SOURCE_WORDS,
  comparedRows,
  counts,
  isKind,
  isSource,
  listedProfiles,
  openedRow,
  panelOf,
  sortBy,
  togglePick,
  type ProfilesAddress,
  type ValidatorState,
} from "./model";
import { ProfileSheet } from "./ProfileSheet";
import { ProfileTable } from "./ProfileTable";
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
  /** How many rows of the list are drawn. */
  shown: number;
  /** The Check a profile file dialog is open. */
  validatorOpen: boolean;
  validator: ValidatorState;
  onAddress: (address: ProfilesAddress) => void;
  onSearch: (text: string) => void;
  onMore: () => void;
  onBacktest: (id: string) => void;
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

const KIND_OPTIONS = [
  { value: "all", label: "All" },
  { value: "spot", label: KIND_WORDS.spot },
  { value: "stock", label: KIND_WORDS.stock },
  { value: "future", label: KIND_WORDS.future },
];

export function ProfilesView(props: ProfilesViewProps) {
  const { state } = props;
  const { platform, widthClass } = useDevice();
  const now = useNow();
  const data = state.data;

  if (state.status === "loading") {
    return (
      <Screen title="Profiles" subtitle="Loading the profiles">
        <SplitPanel
          main={
            <Stack gap={2}>
              <Skeleton label="Loading the filters" shape="rows" rows={1} />
              <Skeleton label="Loading the profiles" shape="table" rows={8} slow={state.slow} />
            </Stack>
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
  const subtitle = `${formatCount(total.builtin)} built-in, ${formatCount(total.custom)} custom${invalid}. Updated ${formatAgo(state.fetched_at, now)}.`;

  if (platform === "app") {
    return <AppProfiles {...props} items={data.items} subtitle={subtitle} stale={stale} />;
  }

  const address = { ...props.address, q: props.search };
  const matches = listedProfiles(data.items, address);
  const visible = matches.slice(0, props.shown);
  const panel = panelOf(data.items, matches, address);
  const picked = comparedRows(data.items, address.compare).length;
  return (
    <Screen title="Profiles" subtitle={subtitle}>
      {stale}
      <SplitPanel
        wide={panel?.kind === "compare"}
        main={
          <Stack gap={2}>
            <Toolbar
              label="Filter profiles"
              start={<Filters {...props} />}
              end={
                <>
                  <Text size="sm" tone="muted" announce>
                    {pickWords(picked)}
                  </Text>
                  {panel?.kind !== "compare" && picked >= 2 ? (
                    <Button label="Show differences" size="sm" onPress={() => props.onAddress({ ...address, profile: null })} />
                  ) : null}
                  {picked > 0 && panel?.kind !== "compare" ? (
                    <Button label="Clear picks" size="sm" variant="ghost" onPress={() => props.onAddress({ ...address, compare: [] })} />
                  ) : null}
                </>
              }
            />
            {matches.length === 0 ? (
              <NoMatch {...props} total={data.items.length} />
            ) : (
              <ProfileTable
                rows={visible}
                address={address}
                current={panel?.kind === "sheet" ? panel.row.id : null}
                onOpen={(id) => props.onAddress({ ...address, profile: id })}
                onPick={(id) => props.onAddress(togglePick(address, id))}
                onSort={(key) => props.onAddress(sortBy(address, key))}
              />
            )}
            <More matches={matches.length} visible={visible.length} onMore={props.onMore} />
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

function pickWords(picked: number): string {
  if (picked === 0) {
    return `Tick 2 or ${COMPARE_LIMIT} to compare`;
  }
  if (picked === 1) {
    return "1 picked: tick one more";
  }
  return picked >= COMPARE_LIMIT ? `${picked} picked, the most` : `${picked} picked`;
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

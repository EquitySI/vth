import type { BotListItem, BotsView as BotsData } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  EmptyState,
  HarnessBadge,
  Heading,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Text,
  TextField,
  RowList,
  useDevice,
  type RowItem,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCount, plural } from "../shared/format";
import { AppBots } from "./AppBots";
import { NewBotDialog, type NewBotDialogProps } from "./NewBotDialog";
import type { BotsManage } from "./manage";
import { PAGE, pageOf, type BotChange, type BotGroup, type BotsUi } from "./bots";
import { botStatus, harnessText, lastSessionText } from "./format";

// S-21: the bots by department (Spec 16 section 18.21): what each is for, who answers in chat, whether it is
// on. The PC also creates bots from a template; the tablet and the phone only look (section 12.2).

export interface BotsViewProps {
  state: ScreenState<BotsData>;
  ui: BotsUi;
  /** Conversations added while the page was open: said in words above the list and announced. */
  changes?: readonly BotChange[] | undefined;
  /** The list pane of a tablet: no actions in the header. */
  compact?: boolean | undefined;
  /** The id of the open bot (the tablet's list pane): its row says Open. */
  active?: string | undefined;
  onRetry: () => void;
  onQuery: (value: string) => void;
  onMore: () => void;
  onOpen: (id: string) => void;
  onSchedules: () => void;
  onNew: () => void;
  /** The PC's menus to delete a bot and to make, edit and remove a department (Spec 31 section 10.3). */
  manage?: BotsManage | undefined;
  /** The phone and tablet's add button: a new chat. */
  onNewChat?: (() => void) | undefined;
  dialog: Pick<NewBotDialogProps, "onPick" | "onName" | "onDepartment" | "onHarness" | "onMoreChoices" | "onCreate" | "onClose">;
}

/** More bots than this and the page gets a search field. */
const SEARCH_FROM = 8;

function rowOf(bot: BotListItem, now: Date, active: string | undefined, onOpen: (id: string) => void, manage: BotsManage | undefined): RowItem {
  const status = botStatus(bot);
  return {
    id: bot.id,
    // The harness it answers with is drawn as that provider's own coloured mark beside its name (UX-08j).
    primary: (
      <Stack direction="row" gap={2} align="center">
        {bot.harness.name ? <HarnessBadge harness={bot.harness.name} size={20} /> : null}
        <Text tone={bot.enabled ? "default" : "muted"} weight="medium">
          {bot.name}
        </Text>
      </Stack>
    ),
    secondary: `${bot.description.replace(/\.$/, "")} · ${lastSessionText(bot, now)}`,
    trailing: (
      <>
        {bot.id === active ? <Badge label="Open" tone="info" /> : null}
        {bot.is_head ? <Badge label="Head" quiet /> : null}
        {bot.enabled ? <Badge label={harnessText(bot.harness)} tone="muted" quiet /> : <Badge label="Cannot be chatted with" tone="muted" quiet />}
        <Badge label={status.label} tone={status.tone} />
      </>
    ),
    onPress: () => onOpen(bot.id),
    openLabel: `Open ${bot.name}`,
    ...(manage ? { action: manage.rowMenu(bot), actionAt: "end" as const } : {}),
  };
}

/** The ids that are no department: the chief of staff and the bots with none. */
const NOT_A_DEPARTMENT = new Set(["chief", "none"]);

function GroupList({ group, now, active, onOpen, manage }: { group: BotGroup; now: Date; active: string | undefined; onOpen: (id: string) => void; manage: BotsManage | undefined }) {
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="center" wrap>
        <Heading level={2}>{group.title}</Heading>
        <Text size="sm" tone="muted">
          {group.head ? `${plural(group.items.length, "bot")} · head: ${group.head}` : plural(group.items.length, "bot")}
        </Text>
        {manage && !NOT_A_DEPARTMENT.has(group.id) ? manage.groupMenu(group) : null}
      </Stack>
      {group.items.length > 0 ? <RowList label={`${group.title} bots`} items={group.items.map((bot) => rowOf(bot, now, active, onOpen, manage))} /> : <Text tone="muted">No bots in this department yet. Pick it when you make a bot.</Text>}
    </Stack>
  );
}

export function BotsView(props: BotsViewProps) {
  const { state, ui, changes = [], compact = false, onRetry } = props;
  const { platform } = useDevice();
  const now = useNow();
  const pc = platform === "pc";
  const data = state.data;
  if (!pc) {
    return <AppBots {...props} />;
  }
  const aside = compact ? undefined : (
    <>
      <Button icon="calendar" variant="secondary" label="Schedules" onPress={props.onSchedules} />
      {props.manage?.newDepartment()}
      <Button icon="plus" variant="primary" label="New bot" popup="dialog" onPress={props.onNew} />
    </>
  );
  if (state.status === "loading") {
    return (
      <Screen title="Bots" aside={aside}>
        <Skeleton label="Loading the bots" shape="table" rows={6} slow={state.slow} />
      </Screen>
    );
  }
  if (data === null) {
    return (
      <Screen title="Bots" aside={aside}>
        <Notice tone="danger" title="The bots did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const page = pageOf(data, ui.query, ui.limit);
  // A department with no bots has no row to draw, but it is still there to rename or delete: it is listed with the
  // departments, before the bots that have none.
  const drawn = new Set(page.groups.map((group) => group.id));
  const empty: BotGroup[] =
    props.manage && ui.query.trim() === "" ? data.departments.filter((department) => !drawn.has(department.id)).map((department) => ({ id: department.id, title: department.name, head: null, items: [] })) : [];
  const loose = page.groups.findIndex((group) => group.id === "none");
  const groups = loose < 0 ? [...page.groups, ...empty] : [...page.groups.slice(0, loose), ...empty, ...page.groups.slice(loose)];
  const bots = data.items.filter((bot) => bot.kind === "bot");
  const departments = new Set(bots.map((bot) => bot.department).filter((id) => id !== null));
  const subtitle = `${plural(data.items.length, "bot")} in ${plural(departments.size, "department")}`;
  return (
    <Screen title="Bots" subtitle={subtitle} aside={aside}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The bots could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {changes.slice(-2).map((change) => (
        <Notice key={`${change.id}-${change.at}`} tone="info" title={`${change.name} has a new conversation`}>
          {`${change.title}. Its row below shows it.`}
        </Notice>
      ))}
      {state.status === "empty" ? (
        <EmptyState icon="bot" title="No bots yet" headingLevel={2}>
          Create one with New bot. The chief of staff below answers until then.
        </EmptyState>
      ) : null}
      {data.items.length >= SEARCH_FROM ? (
        <TextField label="Find a bot" icon="search" value={ui.query} onChange={props.onQuery} placeholder="Name or what it does" />
      ) : null}
      {page.matched === 0 ? (
        <Text tone="muted">{`No bot matches "${ui.query.trim()}".`}</Text>
      ) : (
        <Stack gap={5}>
          {groups.map((group) => (
            <GroupList key={group.id} group={group} now={now} active={props.active} onOpen={props.onOpen} manage={props.manage} />
          ))}
        </Stack>
      )}
      {page.matched > page.shown ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Text tone="muted" announce>{`Showing ${formatCount(page.shown)} of ${formatCount(page.matched)} bots`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(PAGE, page.matched - page.shown)} more`} onPress={props.onMore} />
        </Stack>
      ) : null}
      {ui.form ? <NewBotDialog form={ui.form} {...props.dialog} /> : null}
    </Screen>
  );
}

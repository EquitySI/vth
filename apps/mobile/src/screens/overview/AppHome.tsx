import type { ScreenState } from "../../design/contract/common";
import type { LiveAccount, RecentRun } from "../../design/contract/overview";
import { Badge, Dot, GroupList, Icon, Inline, Notice, Parts, Section, Stack, type DotTone } from "../../design/primitives";
import { ResultLine } from "../runs/metricColumns";
import { useNow } from "../shared/clock";
import { formatAgo, plural } from "../shared/format";
import { AppFrame } from "./AppFrame";
import { ACCOUNT_STATUS } from "../trading-shared/words";
import { SHORTCUTS } from "./Cards";
import { runState } from "./format";
import { SIGN_IN_ON_PC, needsSignInTitle } from "./home";
import { RECENT_LIMIT, liveCounts } from "./overview";

// The phone and tablet's Home below the figures: the live accounts, the latest runs and "Go to", as grouped lists.
// Halt on an account is NEXT-52's: it adds the button and its sheet over `connectors halt`.

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info", muted: "muted" };

const toneOf = (tone: string | undefined): DotTone => TONE[tone ?? ""] ?? "muted";

export function AppAccounts({
  state,
  onRetry,
  onOpen,
  says,
}: {
  state: ScreenState<LiveAccount[]>;
  onRetry: () => void;
  onOpen: (address: string) => void;
  says?: boolean | undefined;
}) {
  const counts = liveCounts(state.data ?? []);
  return (
    <AppFrame
      title="Live accounts"
      state={state}
      onRetry={onRetry}
      says={says}
      count={state.data?.length}
      link={{ label: "See all", context: "Accounts", onPress: () => onOpen("/connectors") }}
      empty="No accounts yet. Add one on the PC."
    >
      {(accounts) => (
        <Stack gap={3}>
          {counts.halted > 0 ? (
            <Notice tone="danger" icon="halt" title={`${plural(counts.halted, "account")} halted`}>
              Trading is stopped on them. An account stays halted until it is resumed at the PC.
            </Notice>
          ) : null}
          {counts.needsAuth > 0 ? (
            <Notice tone="warning" icon="lock" title={needsSignInTitle(counts.needsAuth)} action={{ label: "Open account list", onPress: () => onOpen("/connectors") }}>
              {SIGN_IN_ON_PC}
            </Notice>
          ) : null}
          <GroupList
            label="Live accounts"
            rows={accounts.map((account) => {
              const status = ACCOUNT_STATUS[account.status];
              return {
                id: account.key,
                title: account.key,
                mono: true,
                second: (
                  <Inline>
                    <Dot tone={toneOf(status.tone)} label={status.label} />
                    {account.environment === "LIVE" ? <Badge label="Live money" tone="warning" icon="wallet" /> : <Badge label="Sandbox" tone="muted" icon="flask" quiet />}
                  </Inline>
                ),
                onPress: () => onOpen(`/connectors?account=${account.key}`),
                openLabel: `Open account ${account.key}`,
              };
            })}
          />
        </Stack>
      )}
    </AppFrame>
  );
}

export function AppRuns({
  state,
  onRetry,
  onOpen,
}: {
  state: ScreenState<RecentRun[]>;
  onRetry: () => void;
  onOpen: (address: string) => void;
}) {
  const now = useNow();
  return (
    <AppFrame
      title="Latest runs"
      state={state}
      onRetry={onRetry}
      rows={4}
      link={{ label: "See all", context: "runs", onPress: () => onOpen("/runs") }}
      empty="No runs yet. Run a backtest on the PC."
    >
      {(runs) => (
        <GroupList
          label="Latest runs"
          rows={runs.slice(0, RECENT_LIMIT).map((run) => {
            const status = runState(run.state);
            return {
              id: run.id,
              lead: <Dot bare tone={toneOf(status.tone)} label={status.label} />,
              title: run.id,
              mono: true,
              second: <Parts items={[status.label, run.alpha]} />,
              time: formatAgo(run.created, now),
              onPress: () => onOpen(`/runs/${run.id}`),
              openLabel: `Open run ${run.id}`,
              below: run.total_return === null ? undefined : <ResultLine label={`Result of ${run.id}`} metrics={{ ...run }} />,
            };
          })}
        />
      )}
    </AppFrame>
  );
}

export function AppGoTo({ onOpen }: { onOpen: (address: string) => void }) {
  return (
    <Section label="Go to">
      <GroupList
        label="Go to"
        rows={SHORTCUTS.map((shortcut) => ({
          id: shortcut.address,
          lead: <Icon name={shortcut.icon ?? "arrowRight"} size={20} />,
          title: shortcut.label,
          onPress: () => onOpen(shortcut.address),
        }))}
      />
    </Section>
  );
}

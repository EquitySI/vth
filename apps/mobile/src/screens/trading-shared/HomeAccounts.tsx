import type { ScreenState } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import { Badge, Button, Dot, GroupList, Inline, Notice, Stack, type DotTone } from "../../design/primitives";
import { AppFrame } from "../overview/AppFrame";
import { ACCOUNT_STATUS } from "../overview/Cards";
import { SIGN_IN_ON_PC, canHalt, needsSignInTitle } from "../overview/home";
import { liveCounts } from "../overview/overview";
import { plural } from "../shared/format";
import { useHaltControls, withHalted } from "./useHalt";

// Home's live accounts (S-03): a row for each account, opening it, with Halt beside its name on every account that is
// not halted (Spec 16 section 18.3). The Halt button asks the sheet of the route; with no halt given the rows are
// as they were, without the button.

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info", muted: "muted" };

const toneOf = (tone: string | undefined): DotTone => TONE[tone ?? ""] ?? "muted";

export function HomeAccounts({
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
  const halt = useHaltControls();
  const shown = state.data?.map((account) => (halt ? withHalted(account, halt.halted) : account)) ?? null;
  const counts = liveCounts(shown ?? []);
  return (
    <>
      <AppFrame
        title="Live accounts"
        state={shown ? { ...state, data: shown } : state}
        onRetry={onRetry}
        says={says}
        count={shown?.length}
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
                  action:
                    halt && canHalt(account) ? (
                      <Button variant="danger" size="sm" icon="halt" label="Halt" context={account.key} onPress={() => halt.ask(account.key)} />
                    ) : undefined,
                  onPress: () => onOpen(`/connectors?account=${account.key}`),
                  openLabel: `Open account ${account.key}`,
                };
              })}
            />
          </Stack>
        )}
      </AppFrame>
      {halt?.sheet(shown?.find((account) => account.key === halt.model.key) ?? null)}
    </>
  );
}

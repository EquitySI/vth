import type { ReactNode } from "react";
import type { ConnectionsView, GrantRow, GrantsRevoked, ProposalRow } from "../../design/contract/connections";
import {
  Badge,
  Button,
  Card,
  CopyCode,
  Grid,
  Heading,
  KeyValue,
  Notice,
  ProgressBar,
  Stack,
  Table,
  Text,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDate, plural } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import {
  GRANT_COMMAND,
  GRANT_STATE,
  HISTORY_PAGE,
  MODE_TEXT,
  PROPOSAL_STATE,
  activeGrants,
  cancelCommand,
  clock,
  confirmCommand,
  decided,
  fillsCommand,
  leftBehind,
  openOrdersCommand,
  orderSummary,
  pending,
  secondsLeft,
  share,
  untilText,
  valueText,
  type ConnectionsUi,
} from "./connections";

// Acting over MCP (Spec 38 section 7.4): the grants that let a key propose, the proposals that wait for a person,
// and the kill switch. This page lists, denies and revokes; it never creates a grant and never confirms: both
// are typed in a terminal on the same computer (OD-C).

export function ActingTab({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const live = activeGrants(data.grants);
  return (
    <Stack gap={5}>
      <Notice tone="info" icon="shield" title="A client only proposes. You confirm in a terminal.">
        A key with a grant can propose a buy limit order on a sandbox account, inside the grant&apos;s limits. Nothing is
        sent until you type the proposal&apos;s code in a terminal on this computer. This page lists, denies and revokes.
        It never confirms, and it cannot make or widen a grant.
      </Notice>
      {ui.stopped ? <Stopped result={ui.stopped} ui={ui} actions={actions} /> : null}
      <Section
        title="Grants"
        aside={
          live.length > 0 ? (
            <Button variant="danger" icon="halt" label="Revoke all grants" popup="dialog" onPress={actions.onAskRevokeGrants} />
          ) : null
        }
      >
        {data.grants.length === 0 ? null : (
          <Grid min={440} gap={4}>
            {data.grants.map((grant) => (
              <GrantCard key={grant.id} grant={grant} actions={actions} />
            ))}
          </Grid>
        )}
        <GrantHelp ui={ui} actions={actions} none={data.grants.length === 0} />
      </Section>
      <Section title="Waiting for you">
        <Waiting proposals={pending(data.proposals)} ui={ui} actions={actions} />
      </Section>
      <Section title="Earlier proposals">
        <History proposals={decided(data.proposals)} ui={ui} actions={actions} />
      </Section>
    </Stack>
  );
}

const NO_COMMAND = "No command: the account is not in the expected form.";

/** A command to copy, or the words that none can be made: a value the server sent that fails its rule goes into no command. */
function Command({
  label,
  command,
  id,
  ui,
  actions,
}: {
  label: string;
  command: string | null;
  id: string;
  ui: ConnectionsUi;
  actions: ConnectionsActions;
}) {
  if (command === null) {
    return <Text tone="danger">{`No command can be made for ${label}: an id or an account is not in the expected form.`}</Text>;
  }
  return <CopyCode label={label} value={command} copied={ui.copied === id} onCopy={() => actions.onCopy(id, command)} />;
}

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={3} align="center" justify="between" wrap>
        <Heading level={2}>{title}</Heading>
        {aside}
      </Stack>
      {children}
    </Stack>
  );
}

// ------------------------------------------------------------------------------------------------- the grants

function GrantCard({ grant, actions }: { grant: GrantRow; actions: ConnectionsActions }) {
  const now = useNow();
  const state = GRANT_STATE[grant.state];
  const active = grant.state === "active";
  return (
    <Card
      fill
      title={grant.account}
      headingLevel={3}
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label={MODE_TEXT[grant.mode]} tone={grant.mode === "send" ? "warning" : "info"} quiet />
          <Badge label={state.label} tone={state.tone} dot={active} />
        </Stack>
      }
    >
      <Stack gap={4}>
        <KeyValue
          columns={1}
          items={[
            { label: "Key", value: grant.key_name },
            { label: "Grant id", value: grant.id, mono: true },
            { label: "Ends", value: `${formatDate(grant.expires_at)}, ${untilText(grant.expires_at, now)}` },
            { label: "Largest order", value: `${grant.max_order_value} ${grant.quote}` },
            {
              label: "Symbols",
              value: (
                <Stack direction="row" gap={1} wrap>
                  {grant.symbols.map((symbol) => (
                    <Badge key={symbol.symbol} quiet label={`${symbol.symbol} up to ${symbol.max_qty}`} />
                  ))}
                </Stack>
              ),
            },
            { label: "Time in force", value: grant.tifs.join(", ") },
            { label: "Cancel", value: grant.allow_cancel ? "Allowed, only for orders this key proposed" : "Not allowed" },
          ]}
        />
        <Stack gap={3}>
          <Text weight="medium">Used today</Text>
          <Meter
            label="Orders"
            used={grant.usage.orders_today}
            limit={grant.max_orders_per_day}
            text={`${grant.usage.orders_today} of ${grant.max_orders_per_day}`}
          />
          <Meter
            label="Value"
            used={grant.usage.notional_today}
            limit={grant.max_notional_per_day}
            text={`${grant.usage.notional_today} of ${grant.max_notional_per_day} ${grant.quote}`}
          />
          <Meter
            label="Waiting"
            used={grant.usage.pending}
            limit={grant.max_pending}
            text={`${grant.usage.pending} of ${grant.max_pending}`}
          />
        </Stack>
        {active ? (
          <Stack direction="row" gap={2} wrap>
            <Button
              variant="secondary"
              icon="trash"
              label="Revoke grant"
              context={grant.id}
              popup="dialog"
              onPress={() => actions.onAskRevokeGrant(grant.id)}
            />
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}

function Meter({ label, used, limit, text }: { label: string; used: string | number; limit: string | number; text: string }) {
  const part = share(used, limit);
  const nearly = part >= 0.8;
  return (
    <Stack gap={1}>
      <Text size="sm">{`${label}: ${text}${nearly ? ", nearly used up" : ""}`}</Text>
      <ProgressBar label={`${label}: ${text}`} value={part} tone={nearly ? "warning" : "accent"} />
    </Stack>
  );
}

function GrantHelp({ ui, actions, none }: { ui: ConnectionsUi; actions: ConnectionsActions; none: boolean }) {
  return (
    <Card title={none ? "No key has a grant yet" : "Give a key a grant"} headingLevel={3}>
      <Stack gap={3}>
        <Text tone="muted">
          A grant is typed in a terminal, never here. It names the account, the symbols with the most one order may buy,
          and the limits per order, per day and for the orders that wait. It ends in 24 hours unless you say otherwise,
          and it is never edited: to widen one, revoke it and grant again.
        </Text>
        <CopyCode
          label="Command that gives a key a grant"
          value={GRANT_COMMAND}
          wrap
          copied={ui.copied === "grant"}
          onCopy={() => actions.onCopy("grant", GRANT_COMMAND)}
        />
      </Stack>
    </Card>
  );
}

// ---------------------------------------------------------------------------------------------- the kill switch

function Stopped({ result, ui, actions }: { result: GrantsRevoked; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const left = leftBehind(result);
  const grants = plural(result.revoked.length, "grant");
  return (
    <Notice
      tone="warning"
      icon="halt"
      title={`Acting stopped: ${grants} revoked`}
      action={{ label: "Dismiss", onPress: actions.onDismissStopped, variant: "secondary" }}
    >
      <Stack gap={3}>
        <Text>
          {`${plural(result.voided, "waiting proposal")} voided. No later confirm can send.`}
          {result.in_flight.length > 0
            ? ` ${plural(result.in_flight.length, "proposal")} already being confirmed ${result.in_flight.length === 1 ? "is" : "are"} not stopped: ${result.in_flight.join(", ")}.`
            : ""}
        </Text>
        {left.orders.length === 0 ? (
          <Text>No sent order of these grants can still rest at the venue.</Text>
        ) : (
          <Stack gap={3}>
            <Text weight="medium">{`${plural(left.orders.length, "order")} may still rest at the venue. Cancel each one in a terminal:`}</Text>
            {left.orders.map((order) => (
              <Command
                key={order.client_order_id}
                label={`Cancel ${order.client_order_id}`}
                command={cancelCommand(order)}
                id={`cancel:${order.client_order_id}`}
                ui={ui}
                actions={actions}
              />
            ))}
            <Text weight="medium">To see every open order, and anything that is still unknown:</Text>
            {left.accounts.map((account) => (
              <Command
                key={account}
                label={`Open orders of ${account}`}
                command={openOrdersCommand(account)}
                id={`open:${account}`}
                ui={ui}
                actions={actions}
              />
            ))}
          </Stack>
        )}
      </Stack>
    </Notice>
  );
}

// ------------------------------------------------------------------------------------------------ proposals

function Waiting({ proposals, ui, actions }: { proposals: ProposalRow[]; ui: ConnectionsUi; actions: ConnectionsActions }) {
  if (proposals.length === 0) {
    return <Text tone="muted">Nothing is waiting. A proposal from a client appears here within 10 s.</Text>;
  }
  return (
    <Grid min={440} gap={4}>
      {proposals.map((proposal) => (
        <WaitingCard key={proposal.id} proposal={proposal} ui={ui} actions={actions} />
      ))}
    </Grid>
  );
}

function WaitingCard({ proposal, ui, actions }: { proposal: ProposalRow; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const now = useNow();
  const left = secondsLeft(proposal, now);
  const fresh = ui.fresh.includes(proposal.id);
  const denying = ui.denying.includes(proposal.id);
  const command = confirmCommand(proposal.id);
  return (
    <Card
      fill
      tone={fresh ? "info" : "default"}
      title={proposal.action === "order" ? "Buy limit order" : "Cancel an order"}
      headingLevel={3}
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          {fresh ? <Badge label="New" tone="info" icon="sparkles" /> : null}
          {left > 0 ? (
            <Badge label={`${clock(left)} left`} tone="info" icon="clock" />
          ) : (
            <Badge label="Expired" tone="muted" icon="clock" />
          )}
        </Stack>
      }
    >
      <Stack gap={4}>
        <KeyValue
          columns={1}
          items={[
            { label: "What", value: orderSummary(proposal) },
            { label: "The most it can pay", value: valueText(proposal) },
            { label: "Account", value: proposal.account },
            { label: "Key", value: proposal.key_name },
            { label: "Grant", value: proposal.grant_id, mono: true },
            { label: "Proposal", value: proposal.id, mono: true },
          ]}
        />
        {left > 0 ? (
          <Stack gap={2}>
            <Text weight="medium">Confirm it in a terminal on this computer</Text>
            <Command
              label={`Confirm command for ${proposal.id}`}
              command={command}
              id={`confirm:${proposal.id}`}
              ui={ui}
              actions={actions}
            />
            <Text size="sm" tone="muted">
              The terminal shows the order and a code to type. This page never confirms.
            </Text>
          </Stack>
        ) : (
          <Text tone="muted">It was not confirmed in 5 minutes, so it can no longer be sent.</Text>
        )}
        <Stack direction="row" gap={2} wrap>
          <Button
            variant="secondary"
            icon="close"
            label="Deny"
            context={proposal.id}
            busy={denying}
            disabled={left === 0}
            onPress={() => actions.onDeny(proposal.id)}
          />
        </Stack>
      </Stack>
    </Card>
  );
}

function History({ proposals, ui, actions }: { proposals: ProposalRow[]; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const now = useNow();
  if (proposals.length === 0) {
    return <Text tone="muted">No proposal has been decided yet.</Text>;
  }
  const visible = proposals.slice(0, ui.shown.history);
  return (
    <Stack gap={3}>
      <Table
        label="Earlier proposals"
        rows={visible}
        rowKey={(row) => row.id}
        columns={[
          { key: "when", header: "When", primary: true, cell: (row: ProposalRow) => formatAgo(row.created_at, now) },
          {
            key: "what",
            header: "What",
            cell: (row: ProposalRow) => (
              <Stack gap={1}>
                <Text>{orderSummary(row)}</Text>
                <Text size="sm" tone="muted">{`${valueText(row)} on ${row.account}`}</Text>
              </Stack>
            ),
          },
          { key: "key", header: "Key", optional: true, cell: (row: ProposalRow) => row.key_name },
          { key: "state", header: "State", cell: (row: ProposalRow) => <StateBadge state={row.state} /> },
          { key: "outcome", header: "Outcome", optional: true, cell: (row: ProposalRow) => <Outcome row={row} /> },
          { key: "id", header: "Proposal", optional: true, cell: (row: ProposalRow) => <Text variant="mono">{row.id}</Text> },
        ]}
      />
      {proposals.length > visible.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Button
            variant="secondary"
            label={`Show ${Math.min(HISTORY_PAGE, proposals.length - visible.length)} more`}
            onPress={() => actions.onMore("history")}
          />
          <Text size="sm" tone="muted">{`Showing ${formatCount(visible.length)} of ${formatCount(proposals.length)} proposals`}</Text>
        </Stack>
      ) : null}
    </Stack>
  );
}

function StateBadge({ state }: { state: ProposalRow["state"] }) {
  const word = PROPOSAL_STATE[state];
  return <Badge label={word.label} tone={word.tone} />;
}

function Outcome({ row }: { row: ProposalRow }) {
  const message = row.outcome?.message ?? null;
  const code = row.outcome?.code ?? null;
  if (row.state === "UNKNOWN") {
    return (
      <Stack gap={1}>
        <Text>{message ?? "The send may have reached the venue."}</Text>
        <Text size="sm" tone="muted">Never sent again. Check it in a terminal:</Text>
        <Text size="sm" variant="mono">{openOrdersCommand(row.account) ?? NO_COMMAND}</Text>
        <Text size="sm" variant="mono">{fillsCommand(row.account) ?? NO_COMMAND}</Text>
      </Stack>
    );
  }
  if (!message && !code) {
    return <Text tone="muted">-</Text>;
  }
  return <Text>{code && message ? `${code}: ${message}` : (message ?? code ?? "")}</Text>;
}

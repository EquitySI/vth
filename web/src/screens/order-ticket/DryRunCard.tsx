import type { DryRunAnswer, OrderProblem } from "../../design/contract/orders";
import { Badge, Card, KeyValue, Notice, RowList, Skeleton, Stack, Text } from "../../design/primitives";
import { SOURCE_WORDS, checkLabel, withUnit } from "./format";
import { Reason } from "./reason";
import { dryIsCurrent, type Block, type TicketUi } from "./ticket";

// The dry run of the Order ticket: what the service checked before anything is sent (Spec 33 D8, D10): the
// instrument's limits, the caps currency, the valuation and each cap. Every check is listed, passed or not.

function Problems({ problems }: { problems: OrderProblem[] }) {
  return (
    <RowList
      label="Problems with the order"
      items={problems.map((problem, index) => ({
        id: `${problem.field}-${index}`,
        primary: <Text variant="mono" weight="medium">{problem.field}</Text>,
        secondary: <Reason text={problem.message} />,
        trailing: <Badge label="Failed" tone="danger" icon="alert" />,
      }))}
    />
  );
}

function Answer({ answer }: { answer: DryRunAnswer }) {
  const { dry_run: dry, audit } = answer;
  const { risk } = dry;
  return (
    <Stack gap={4}>
      <Text weight="medium">
        {dry.would_submit
          ? "It passed for exactly these values. Nothing was sent."
          : "It did not pass, so nothing would be sent. Fix what is marked Failed, then run it again."}
      </Text>
      <KeyValue
        items={[
          { label: "Order value", value: withUnit(risk.order_value, risk.currency) },
          { label: "Valued at", value: risk.price_source ? SOURCE_WORDS[risk.price_source] : "-" },
          { label: "Largest order", value: withUnit(risk.cap, risk.currency) },
          { label: "Caps currency", value: risk.currency ?? "Not set" },
        ]}
      />
      {dry.problems.length > 0 ? <Problems problems={dry.problems} /> : null}
      <RowList
        label="Checks of the dry run"
        items={risk.checks.map((check) => ({
          id: check.name,
          primary: checkLabel(check.name),
          secondary: <Reason text={check.detail} />,
          trailing: check.ok ? <Badge label="Passed" tone="success" icon="check" /> : <Badge label="Failed" tone="danger" icon="alert" />,
        }))}
      />
      <Text size="sm" tone="muted">{`Audit: a dry run row was written to ${audit.file}, with sent: no.`}</Text>
    </Stack>
  );
}

const OFF_WORDS: Record<Block, string> = {
  halted: "The account is halted, so there is nothing to check: it takes no new order. Resume it at the PC first.",
  "no-session": "The account has no session, so there is nothing to check: it takes no order. Sign in at the PC first.",
};

export function DryRunCard({ ui, block, onRetry }: { ui: TicketUi; block: Block | null; onRetry: () => void }) {
  const { dry } = ui;
  if (block !== null) {
    return (
      <Card title="Dry run" actions={<Badge label="Off" tone="muted" />}>
        <Text tone="muted">{OFF_WORDS[block]}</Text>
      </Card>
    );
  }
  const current = dryIsCurrent(ui);
  const badge =
    dry.phase === "done" && current && dry.answer ? (
      dry.answer.dry_run.would_submit ? <Badge label="Passed" tone="success" icon="check" announce /> : <Badge label="Did not pass" tone="danger" icon="alert" announce />
    ) : dry.phase === "running" ? (
      <Badge label="Running" tone="info" />
    ) : (
      <Badge label="Not run" tone="muted" />
    );
  return (
    <Card title="Dry run" actions={badge}>
      {dry.phase === "running" ? (
        <Skeleton label="Running the dry run" shape="rows" rows={4} />
      ) : dry.phase === "failed" && dry.error ? (
        <Notice tone="danger" title={`The dry run did not run: ${dry.error.code}`} action={{ label: "Try again", onPress: onRetry }}>
          {`${dry.error.message}${dry.error.problems[0] ? ` (${dry.error.problems[0].field})` : ""} Nothing was sent.`}
        </Notice>
      ) : dry.phase === "done" && current && dry.answer ? (
        <Answer answer={dry.answer} />
      ) : (
        <Text tone="muted">
          Not run yet. A dry run sends nothing. It checks the order against the instrument's limits and the account's caps, and values it at the venue's price. Submit stays off until it passes.
        </Text>
      )}
    </Card>
  );
}

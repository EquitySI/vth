import { useT } from "../../i18n";
import type { ExampleAccount, ExampleFund, ExampleItem, ExampleStatus, ExampleStep } from "../../design/contract/settings";
import { Badge, CopyCode, Disclosure, Heading, ProgressBar, RowList, Stack, StatusChip, Steps, Text, type RowItem, type StepItem } from "../../design/primitives";
import {
  ITEM_TONE,
  SECRET_MASK,
  STEP_LOOK,
  STEP_WORD,
  countsOfItems,
  endedCount,
  firstFailed,
  isRunning,
  itemGroups,
  itemReason,
  itemWord,
  progressLine,
  progressShare,
  type ItemGroup,
} from "./fund";

// The example fund's parts: an item's state chip, the progress of a job with its 15 steps, and the item list. View only:
// props in, callbacks out. The Settings Examples tab and the first-run welcome draw them. An account's credentials show
// as set or not set with a fixed mask: no value is in the props, and nothing here takes one.

/** An item's state in words, with a tint and an icon; a failure opens its code and message. */
export function ExampleItemChip({ item, status }: { item: ExampleItem; status: ExampleStatus }) {
  const failure = item.state === "failed" && item.error ? `${item.error.code}: ${item.error.message}` : undefined;
  return <StatusChip label={itemWord(item, status)} tone={ITEM_TONE[item.state]} reason={failure} reasonTitle={failure ? "Why it failed" : undefined} />;
}

/** "12 agents, 5 departments, ..." of the items, each count in the person's language. */
export function ExampleCounts({ items }: { items: readonly ExampleItem[] }) {
  const t = useT();
  return (
    <Text weight="medium" verbatim>
      {countsOfItems(items)
        .map((count) => t(count))
        .join(", ")}
    </Text>
  );
}

function stepItem(step: ExampleStep): StepItem {
  return {
    id: String(step.index),
    label: step.label,
    state: STEP_LOOK[step.state],
    word: STEP_WORD[step.state],
    error: step.error ? `${step.error.code}: ${step.error.message}` : undefined,
    note: step.reason ?? undefined,
  };
}

/** The 15 steps of a setup or an undo, each with its state in words. */
export function ExampleStepList({ status }: { status: ExampleStatus }) {
  return <Steps label={status.job?.kind === "undo" ? "Steps of the undo" : "Steps of the setup"} steps={status.steps.map(stepItem)} dense single />;
}

export interface ExamplesProgressProps {
  status: ExampleStatus;
  /** The page found the job running (it was opened or reloaded): it follows it instead of starting one. */
  continuing: boolean;
}

function jobLine(status: ExampleStatus, continuing: boolean): string {
  const undo = status.job?.kind === "undo";
  if (!isRunning(status)) {
    return undo ? "The undo ended." : "The setup ended.";
  }
  if (continuing) {
    return "Continuing this job: it does not start again.";
  }
  return undo ? "The undo goes on if you close this page." : "The setup goes on if you close this page.";
}

/** The progress of a setup or an undo: the step that runs, the bar with its count, and the job that survives a reload. */
export function ExamplesProgress({ status, continuing }: ExamplesProgressProps) {
  const job = status.job?.id;
  const tone = firstFailed(status) ? "danger" : isRunning(status) ? "accent" : status.phase === "partial" ? "warning" : "success";
  return (
    <Stack gap={3}>
      <Stack gap={2}>
        <Text weight="medium" announce>
          {progressLine(status)}
        </Text>
        <ProgressBar label={status.job?.kind === "undo" ? "Undo progress" : "Setup progress"} value={progressShare(status)} tone={tone} />
        <Text size="sm" tone="muted">{`${endedCount(status.steps)} of ${status.total} steps`}</Text>
      </Stack>
      {job ? (
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label={`Job ${job}`} icon="terminal" quiet />
          <Text size="sm" tone="muted">
            {jobLine(status, continuing)}
          </Text>
        </Stack>
      ) : null}
    </Stack>
  );
}

// ---- the accounts ----

export interface AccountProps {
  account: ExampleAccount;
  item: ExampleItem;
  /** The account whose command was copied last. */
  copied: string | null;
  onCopy: (account: string, command: string) => void;
}

/** What a sandbox account needs: each credential set or not, and the command the person types at the terminal. */
export function AccountNeeds({ account, item, copied, onCopy }: AccountProps) {
  const { key, command } = account;
  const needs = item.state === "needs_secret" || item.state === "needs_otp";
  return (
    <Stack gap={2}>
      <Stack gap={1}>
        {account.fields.map((field) => (
          <Stack key={field.name} direction="row" gap={2} align="center" wrap>
            <Text size="sm">{field.label}</Text>
            {field.set ? (
              <Text size="sm" variant="mono" verbatim>
                {SECRET_MASK}
              </Text>
            ) : null}
            <Badge label={field.set ? "Set" : "Not set"} tone={field.set ? "success" : "warning"} icon={field.set ? "check" : "alert"} quiet />
          </Stack>
        ))}
      </Stack>
      {needs && command ? (
        <Stack gap={1}>
          <Text size="sm" tone="muted">
            {item.state === "needs_otp" ? "Sign in at the terminal of this PC, then choose Set up again:" : "Set it at the terminal of this PC, then choose Set up again:"}
          </Text>
          <CopyCode label={`Command for ${key}`} value={command} copied={copied === key} onCopy={() => onCopy(key, command)} />
          {account.needs_otp ? (
            <Text size="sm" tone="muted">
              The terminal asks for the one-time code: it is never entered here.
            </Text>
          ) : null}
        </Stack>
      ) : null}
    </Stack>
  );
}

// ---- the item list ----

export interface ExampleItemListProps {
  status: ExampleStatus;
  fund: ExampleFund;
  copied: string | null;
  onCopy: AccountProps["onCopy"];
  /** Open an address: a run. */
  onOpen: (address: string) => void;
}

/** The line under an item's name, from the manifest. */
function aboutItem(item: ExampleItem, fund: ExampleFund): string {
  switch (item.kind) {
    case "agent": {
      const agent = fund.agents.find((one) => one.id === item.id);
      if (!agent?.available) {
        return agent?.reason ?? "not in the example";
      }
      const department = fund.departments.find((one) => one.id === agent.department)?.name ?? agent.department;
      return `${item.id} · ${department} · template ${agent.template ?? "-"}`;
    }
    case "department": {
      const head = fund.departments.find((one) => one.id === item.id)?.head;
      return head ? `head ${head}` : "no head";
    }
    case "schedule": {
      const schedule = fund.schedules.find((one) => one.id === item.id);
      return schedule ? `${schedule.agent} · ${schedule.cron} UTC · paused` : "paused";
    }
    case "strategy":
      return `a book of ${fund.strategy.alphas.join(" and ")}`;
    case "alpha":
      return "demo alpha";
    case "dataset":
      return "simulated on this PC";
    case "run":
      return item.ref ?? item.id;
    case "account": {
      const account = fund.accounts.find((one) => one.key === item.id);
      return account?.kind === "fake" ? "fake venue: no order leaves this PC" : `${account?.venue ?? item.id} sandbox: never live`;
    }
    case "guide":
      return "in your home folder";
  }
}

function rowOf(item: ExampleItem, { status, fund, copied, onCopy, onOpen }: ExampleItemListProps): RowItem {
  const account = item.kind === "account" ? fund.accounts.find((one) => one.key === item.id) : undefined;
  const run = item.kind === "run" && (item.state === "done" || item.state === "skipped") ? item.ref : null;
  const reason = itemReason(item);
  const fields = account && account.fields.length > 0 ? <AccountNeeds account={account} item={item} copied={copied} onCopy={onCopy} /> : null;
  return {
    id: `${item.kind}:${item.id}`,
    primary: <Text verbatim>{item.name}</Text>,
    secondary: aboutItem(item, fund),
    trailing: <ExampleItemChip item={item} status={status} />,
    ...(run ? { onPress: () => onOpen(`/research/runs/${encodeURIComponent(run)}`), openLabel: "Open the run" } : {}),
    below:
      reason || fields ? (
        <Stack gap={2}>
          {reason ? (
            <Text size="sm" tone="muted">
              {reason}
            </Text>
          ) : null}
          {fields}
        </Stack>
      ) : undefined,
  };
}

function Group({ group, ...props }: { group: ItemGroup } & ExampleItemListProps) {
  const list = <RowList label={group.title} items={group.items.map((item) => rowOf(item, props))} />;
  if (group.id === "research") {
    // 13 rows that rarely need the person: folded, unless one of them failed.
    const failed = group.items.some((item) => item.state === "failed");
    return (
      <Disclosure key={String(failed)} label={group.title} note={`${group.items.length} items`} defaultOpen={failed}>
        {list}
      </Disclosure>
    );
  }
  return (
    <Stack gap={1}>
      <Heading level={3}>{group.title}</Heading>
      {list}
      {group.id === "accounts" ? (
        <Text size="sm" tone="muted">
          Sandbox accounts use the credentials set on this PC. Their values are never shown.
        </Text>
      ) : null}
    </Stack>
  );
}

/** Every item of the example in its groups, each row with its state in words. */
export function ExampleItemList(props: ExampleItemListProps) {
  return (
    <Stack gap={4}>
      {itemGroups(props.status.items).map((group) => (
        <Group key={group.id} group={group} {...props} />
      ))}
    </Stack>
  );
}

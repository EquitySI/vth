import { useEffect } from "react";
import type { ErrorView } from "../../design/contract/common";
import { Button, Card, Disclosure, Grid, Icon, Notice, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { ExampleUnread } from "../settings/ExamplesTab";
import { isRunning, itemsThatNeedYou, itemsThere } from "./fund";
import { AccountNeeds, ExampleCounts, ExampleItemChip, ExamplesProgress, ExampleStepList } from "./FundParts";
import { useExampleFund, type ExampleFundActions, type ExampleFundOptions, type FundData, type FundUi } from "./useExampleFund";
import { needsTitle, partialTitle, welcomeFacts, welcomeShape } from "./welcome";

// The first-run welcome (`/welcome`, PC): the offer of the full example fund, then its progress on the same page, then
// what was made. There is no question before it: the page itself says what the press does. The job is the server's, so a
// reload finds it and follows it.

export interface WelcomeProps extends ExampleFundOptions {
  /** The person chose: `/` is Home from now on. */
  onFirstRunOver: () => void;
}

interface PartProps {
  data: FundData;
  ui: FundUi;
  actions: ExampleFundActions;
  /** Leave for an address: the first run is over. */
  leave: (address: string) => void;
}

function Facts({ fund }: Pick<FundData, "fund">) {
  return (
    <Grid min={200} gap={3}>
      {welcomeFacts(fund).map((fact) => (
        <Card key={fact.title} fill>
          <Stack gap={2}>
            <Icon name={fact.icon} size={18} />
            <Text weight="bold">{fact.title}</Text>
            <Text tone="muted" size="sm">
              {fact.line}
            </Text>
          </Stack>
        </Card>
      ))}
    </Grid>
  );
}

function Offer({ actions, leave }: PartProps) {
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} wrap align="center">
        <Button label="Set up full example" icon="sparkles" onPress={actions.onSetup} />
        <Button label="Start empty" variant="secondary" onPress={() => leave("/")} />
        <Button label="Take the tutorial" variant="link" onPress={() => leave("/tutorial")} />
      </Stack>
      <Text tone="muted" size="sm">
        Set up once; undo any time in Settings, Examples.
      </Text>
    </Stack>
  );
}

function Progress({ data: { status }, ui }: PartProps) {
  return (
    <Card title={isRunning(status) ? "Setting up the example" : "The setup's steps"}>
      <Stack gap={3}>
        <ExamplesProgress status={status} continuing={ui.following} />
        <Disclosure label="All steps" note={`${status.total} steps`} defaultOpen={status.phase === "partial"}>
          <ExampleStepList status={status} />
        </Disclosure>
      </Stack>
    </Card>
  );
}

function Made({ data: { status }, leave, title }: PartProps & { title: string }) {
  return (
    <Card title={title} tone="success">
      <Stack gap={3}>
        <ExampleCounts items={itemsThere(status.items)} />
        <Stack direction="row" gap={2} wrap align="center">
          <Button label="Open Home" icon="home" onPress={() => leave("/")} />
          <Button label="Meet the team" variant="secondary" icon="bot" onPress={() => leave("/agents")} />
          <Button label="See what was made" variant="link" onPress={() => leave("/settings?tab=examples")} />
        </Stack>
      </Stack>
    </Card>
  );
}

function NeedsYou({ data: { status, fund }, ui, actions }: PartProps) {
  const items = itemsThatNeedYou(status.items);
  if (items.length === 0) {
    return null;
  }
  return (
    <Card title="Items that need you" tone="warning">
      <Stack gap={4}>
        <Text>{needsTitle(items)}</Text>
        {items.map((item) => {
          const account = fund.accounts.find((one) => one.key === item.id);
          return (
            <Stack key={item.id} gap={2}>
              <Stack direction="row" gap={2} align="center" wrap>
                <Text variant="mono" weight="medium" verbatim>
                  {item.id}
                </Text>
                <ExampleItemChip item={item} status={status} />
              </Stack>
              {account ? <AccountNeeds account={account} item={item} copied={ui.copied} onCopy={actions.onCopy} /> : null}
            </Stack>
          );
        })}
        <Stack direction="row">
          <Button label="Set up again" variant="secondary" icon="refresh" onPress={actions.onSetup} />
        </Stack>
        <Text tone="muted" size="sm">
          Secrets are never shown here and never typed here.
        </Text>
      </Stack>
    </Card>
  );
}

function Part(props: PartProps) {
  const { data, ui, actions, leave } = props;
  switch (welcomeShape(data.status, ui.started === "setup")) {
    case "offer":
      return (
        <>
          <Facts fund={data.fund} />
          <Offer {...props} />
        </>
      );
    case "running":
      return (
        <>
          <Facts fund={data.fund} />
          <Progress {...props} />
        </>
      );
    case "busy":
      return (
        <Notice
          tone="warning"
          title={data.status.busy ? "Examples are being generated on this PC" : "The example is being removed on this PC"}
          action={{ label: "Open Home", onPress: () => leave("/"), variant: "secondary" }}
        >
          This page follows it and offers the setup when it ends.
        </Notice>
      );
    case "done":
      return (
        <>
          <Made {...props} title="The example is ready" />
          <NeedsYou {...props} />
        </>
      );
    case "already":
      return (
        <>
          <Made {...props} title="The example is already set up" />
          <NeedsYou {...props} />
        </>
      );
    case "partial":
      return (
        <>
          <Notice
            tone="danger"
            title={partialTitle(data.status)}
            action={{ label: "Set up again", onPress: actions.onSetup, variant: "primary" }}
            secondaryAction={{ label: "Start with what exists", onPress: () => leave("/"), variant: "secondary" }}
          >
            Set up again adds only what is missing. Nothing that exists changes.
          </Notice>
          <Progress {...props} />
        </>
      );
  }
}

function Refused({ error, onDismiss }: { error: ErrorView; onDismiss: () => void }) {
  return (
    <Notice tone="warning" title={error.code === "EXAMPLES_BUSY" ? "Another setup runs" : "The setup did not finish"} secondaryAction={{ label: "Dismiss", onPress: onDismiss }}>
      {`${error.code}: ${error.message}`}
    </Notice>
  );
}

export function Welcome({ onFirstRunOver, ...options }: WelcomeProps) {
  const { state, ui, actions } = useExampleFund(options);
  const ended = state.data?.status.phase === "set_up";
  // An example that is there is no first run, however the person leaves this page.
  useEffect(() => {
    if (ended) {
      onFirstRunOver();
    }
  }, [ended, onFirstRunOver]);
  const leave = (address: string) => {
    onFirstRunOver();
    options.onOpen(address);
  };
  return (
    <Screen
      title="Welcome to Vector Trading"
      large
      subtitle="Look around with a full example, or start with an empty home. You can add or remove the example any time in Settings."
    >
      <Stack gap={4}>
        {ui.refused ? <Refused error={ui.refused} onDismiss={actions.onDismiss} /> : null}
        {state.status === "loading" ? (
          <Skeleton label="Reading the example fund" shape="rows" rows={3} slow={state.slow} />
        ) : state.data ? (
          <Part data={state.data} ui={ui} actions={actions} leave={leave} />
        ) : (
          <>
            <ExampleUnread error={state.error} onRetry={actions.onRetry} />
            <Stack direction="row">
              <Button label="Open Home" variant="secondary" icon="home" onPress={() => leave("/")} />
            </Stack>
          </>
        )}
      </Stack>
    </Screen>
  );
}

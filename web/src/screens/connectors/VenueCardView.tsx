import { Badge, Button, Card, Divider, Heading, Mark, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { VersionLine } from "../switch-version/VersionLine";
import { ModeBadge, StateBadge, StatusBadge } from "./badges";
import { capabilityWords, markOf, marketDataLine, type GroupKey, type PlacedCard } from "./center";
import { INSTALL_STEP } from "./AddAccountDialog";

// One venue of the account center (Spec 16 section 18.18): its mark, its state in words, what it can do,
// where its prices come from, and one line for why it is not connected. The PC adds an account; the
// tablet and the phone only look (Add it on the PC).

export interface VenueCardViewProps {
  card: PlacedCard;
  group: GroupKey;
  /** False while the accounts did not load: the card has no state then. */
  known: boolean;
  /** The PC adds accounts; the app does not. */
  canAdd: boolean;
  open: boolean;
  /** Accounts whose status changed while the page was open. */
  changed: readonly string[];
  /** The account that is open beside the list (tablet). */
  selected?: string | undefined;
  onToggle: () => void;
  onOpenAccount: (key: string) => void;
  onAdd: () => void;
}

const ENVIRONMENTS = [
  { environment: "SANDBOX", title: "Sandbox (test money)" },
  { environment: "LIVE", title: "Live (real money)" },
] as const;

/** The accounts of an open card in two groups, Sandbox then Live, each under the connector it sits under. */
function AccountList({ card, changed, selected, onOpenAccount }: Pick<VenueCardViewProps, "card" | "changed" | "selected" | "onOpenAccount">) {
  return (
    <Stack gap={3}>
      {ENVIRONMENTS.map(({ environment, title }) => {
        const accounts = card.accounts.filter((account) => account.environment === environment);
        return accounts.length === 0 ? null : (
          <Stack key={environment} gap={2}>
            <Text size="sm" weight="medium">{title}</Text>
            {accounts.map((account) => (
              <Stack key={account.key} gap={1}>
                <Text variant="mono" weight="medium">{account.key}</Text>
                <Text size="sm" tone="muted">{`Connector ${account.connector}`}</Text>
                <Stack direction="row" gap={2} align="center" wrap>
                  <ModeBadge environment={account.environment} />
                  <StatusBadge status={account.status} announce={changed.includes(account.key)} />
                  {account.key === selected ? <Badge label="Open" tone="info" quiet /> : null}
                  <Button variant="link" label="Details" context={account.key} onPress={() => onOpenAccount(account.key)} />
                </Stack>
                <VersionLine strategy={account.strategy} />
              </Stack>
            ))}
          </Stack>
        );
      })}
    </Stack>
  );
}

/** What the venue's accounts run, on the closed card; an open card says it on each account's row. */
function Versions({ card }: { card: PlacedCard }) {
  const running = card.accounts.filter((account) => account.strategy !== null);
  return running.length === 0 ? null : (
    <Stack gap={1}>
      {running.map((account) => (
        <Stack key={account.key} direction="row" gap={2} align="center" wrap>
          <Text size="sm" tone="muted">{account.key}</Text>
          <VersionLine strategy={account.strategy} />
        </Stack>
      ))}
    </Stack>
  );
}

function Footer({ card, canAdd, open, onToggle, onOpenAccount, onAdd, changed, selected }: Omit<VenueCardViewProps, "group" | "known">) {
  const toggle =
    card.accounts.length > 0 ? (
      <Button
        variant="secondary"
        size="sm"
        label={open ? "Hide accounts" : `Show ${plural(card.accounts.length, "account")}`}
        context={card.name}
        pressed={open}
        onPress={onToggle}
      />
    ) : null;
  const list = open ? <AccountList card={card} changed={changed} selected={selected} onOpenAccount={onOpenAccount} /> : null;
  switch (card.reason) {
    case null:
      return (
        <Stack gap={3}>
          <Stack direction="row" gap={2} wrap>{toggle}</Stack>
          {list}
          {card.live.built && !card.live.installed ? (
            <Text size="sm" tone="muted">{`Live connector ${card.live.id}: Not installed. ${INSTALL_STEP}.`}</Text>
          ) : null}
        </Stack>
      );
    case "planned":
      return (
        <Stack gap={1} align="start">
          <Badge label="Planned" tone="info" icon="clock" />
          <Text size="sm" tone="muted">Not built yet, so there is nothing to add.</Text>
        </Stack>
      );
    case "needs_auth": {
      const first = card.accounts.find((account) => account.status === "needs_auth") ?? card.accounts[0];
      return (
        <Stack gap={3}>
          <Text size="sm">{`${plural(card.accounts.length, "account")} to sign in again, so ${card.name} is not connected.`}</Text>
          <Stack direction="row" gap={2} wrap>
            {first && canAdd ? <Button variant="secondary" size="sm" icon="key" label="Sign in again" context={card.name} onPress={() => onOpenAccount(first.key)} /> : null}
            {toggle}
          </Stack>
          {canAdd ? null : <Text size="sm" tone="muted">Sign in again at the PC.</Text>}
          {list}
        </Stack>
      );
    }
    case "not_installed":
      return (
        <Stack gap={1}>
          <Text size="sm">{INSTALL_STEP}</Text>
          {card.live.install ? <Text size="sm" variant="mono" tone="muted">{card.live.install}</Text> : null}
        </Stack>
      );
    case "no_account":
      return canAdd ? (
        <Stack direction="row" gap={2} wrap>
          <Button variant="secondary" size="sm" icon="plus" label="Add account" context={card.name} popup="dialog" onPress={onAdd} />
        </Stack>
      ) : (
        <Text size="sm" tone="muted">Add it on the PC</Text>
      );
  }
}

export function VenueCardView(props: VenueCardViewProps) {
  const { card, group, known } = props;
  const words = capabilityWords(card.capabilities, group);
  return (
    <Card fill>
      <Stack gap={3}>
        <Stack direction="row" gap={3} align="center" justify="between" wrap>
          <Stack direction="row" gap={3} align="center">
            <Mark text={markOf(card)} />
            <Stack gap={0}>
              <Heading level={3}>{card.name}</Heading>
              <Text size="sm" tone="muted">{card.region}</Text>
            </Stack>
          </Stack>
          {known ? <StateBadge connected={card.state === "connected"} /> : null}
        </Stack>
        {known && card.connected_env.length > 0 ? (
          <Stack direction="row" gap={2} wrap>
            {card.connected_env.map((environment) => (
              <ModeBadge key={environment} environment={environment} />
            ))}
          </Stack>
        ) : null}
        {card.test ? null : (
          <Stack gap={1}>
            <Text size="sm">{words.join(", ")}</Text>
            <Text size="sm" tone="muted">{marketDataLine(card)}</Text>
            {card.sandbox === null ? <Text size="sm" tone="muted">No test environment: live only</Text> : null}
          </Stack>
        )}
        {known && !props.open ? <Versions card={card} /> : null}
        <Divider />
        {known ? (
          <Footer {...props} />
        ) : (
          <Text size="sm" tone="muted">Its state is not known until the accounts load.</Text>
        )}
      </Stack>
    </Card>
  );
}

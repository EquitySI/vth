import type { AccountHead } from "../../design/contract/connectors";
import { Button, EmptyState, Stack, Text } from "../../design/primitives";

// What an account with no session shows instead of its balances, orders and fills: Connect on the PC (the stored
// credentials), the venue's own steps as the way when those are missing, and where to sign in on the other devices.

export function SignInOnPc({ account, onConnect, onSignIn }: { account: AccountHead; onConnect?: (() => void) | undefined; onSignIn?: (() => void) | undefined }) {
  if (onConnect) {
    return (
      <EmptyState icon="lock" title="Connect to read this account">
        <Stack gap={3}>
          <Text tone="muted">
            {`${account.key} has no session, so its balances, open orders and fills cannot be read. Press Connect: it logs in with the stored credentials.`}
          </Text>
          <Stack direction="row" gap={2} wrap>
            <Button variant="primary" icon="plug" label="Connect" context={account.key} onPress={onConnect} />
            {onSignIn ? <Button variant="secondary" icon="key" label="Sign in step by step" context={account.key} popup="dialog" onPress={onSignIn} /> : null}
          </Stack>
        </Stack>
      </EmptyState>
    );
  }
  return (
    <EmptyState icon="lock" title="Sign in on the PC">
      <Stack gap={3}>
        <Text tone="muted">
          {`${account.key} has no session, so its balances, open orders and fills cannot be read. Sign in at the PC with the venue's own steps.`}
        </Text>
        <Text variant="mono" weight="medium">{`vth connectors auth ${account.key}`}</Text>
        {onSignIn ? (
          <Stack direction="row" gap={2} wrap>
            <Button variant="secondary" icon="key" label="Sign in" context={account.key} popup="dialog" onPress={onSignIn} />
          </Stack>
        ) : null}
      </Stack>
    </EmptyState>
  );
}

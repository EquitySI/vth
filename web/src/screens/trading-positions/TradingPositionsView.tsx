import type { ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingPosition, TradingRows } from "../../design/contract/trading";
import { Button, Card, DenseTable, Notice, Stack, Text, type DenseColumn } from "../../design/primitives";
import { ModeBadge, StatusBadge } from "../connectors/badges";
import { TradingPage } from "../trading-shared/Page";
import { amount, withCurrency } from "../trading-shared/words";

// The positions of every account, an account a block. No profit and no weight: a position's prices are in the instrument's
// quote currency, which nothing names or converts, so the values carry no currency label and nothing adds them
// (Spec 16 section 13.4). Each account loads and fails on its own.

export interface TradingPositionsViewProps {
  state: ScreenState<TradingRows>;
  onRetry: () => void;
  onRetryAccount: (key: string) => void;
  onAccounts: () => void;
  onOpenAccount: (key: string) => void;
}

const columns: DenseColumn<TradingPosition>[] = [
  { key: "symbol", header: "Symbol", primary: true, clip: true, share: 28, full: (p) => p.symbol, cell: (p) => p.symbol },
  { key: "qty", header: "Quantity", align: "end", share: 16, cell: (p) => <Text variant="number">{amount(p.qty)}</Text> },
  { key: "avg", header: "Average price", align: "end", share: 16, drop: 1, cell: (p) => <Text variant="number">{amount(p.avg_price)}</Text> },
  { key: "price", header: "Price", align: "end", share: 16, cell: (p) => <Text variant="number">{amount(p.market_price)}</Text> },
  { key: "value", header: "Value", align: "end", share: 18, cell: (p) => <Text variant="number">{amount(p.market_value)}</Text> },
];

function Block({ account, positions, onOpenAccount, onRetryAccount }: { account: TradingAccount; positions: readonly TradingPosition[] } & Pick<TradingPositionsViewProps, "onOpenAccount" | "onRetryAccount">) {
  return (
    <Card padding={3}>
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Button variant="link" label={account.key} onPress={() => onOpenAccount(account.key)} />
          <ModeBadge environment={account.environment} />
          <StatusBadge status={account.status} />
          {account.read === "read" ? <Text size="sm" tone="muted">{`Equity ${withCurrency(account.equity, account.currency)}`}</Text> : null}
        </Stack>
        {account.read === "failed" ? (
          <Notice tone="warning" title={`${account.key} could not be read`} action={{ label: "Retry", onPress: () => onRetryAccount(account.key) }}>
            {account.error?.message ?? "The read failed."}
          </Notice>
        ) : account.read === "reading" && account.positions === null ? (
          <Text size="sm" tone="muted">Reading...</Text>
        ) : positions.length === 0 ? (
          <Text size="sm" tone="muted">No open positions.</Text>
        ) : (
          <DenseTable label={`Positions of ${account.key}`} columns={columns} rows={positions} rowKey={(p) => p.symbol} />
        )}
      </Stack>
    </Card>
  );
}

export function TradingPositionsView(props: TradingPositionsViewProps) {
  return (
    <TradingPage title="Positions" state={props.state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => {
        const read = book.accounts.filter((account) => account.read !== "not_read");
        const unread = book.accounts.filter((account) => account.read === "not_read");
        return (
          <Stack gap={3}>
            {read.map((account) => (
              <Block
                key={account.key}
                account={account}
                positions={book.positions.filter((position) => position.account === account.key)}
                onOpenAccount={props.onOpenAccount}
                onRetryAccount={props.onRetryAccount}
              />
            ))}
            {unread.length > 0 ? <Text size="sm" tone="muted">{`Not read, needs sign-in: ${unread.map((account) => account.key).join(", ")}`}</Text> : null}
          </Stack>
        );
      }}
    </TradingPage>
  );
}

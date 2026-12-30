import type { AccountHead } from "../../design/contract/connectors";
import type { Instrument } from "../../design/contract/orders";
import { Button, Card, Divider, Grid, Notice, RowList, Segmented, Spinner, Stack, Text, TextField } from "../../design/primitives";
import { priceHint, quantityHint } from "./format";
import { canDryRun, fieldError, type FieldName, type SubmitGate, type TicketUi } from "./ticket";
import type { SymbolSearch } from "./useSymbols";

// The form of the Order ticket: symbol, side, type, quantity, limit price and the order's id. It says what the
// instrument demands (tick, step, minimum) next to the fields, and shows the two buttons in the order the person
// uses them: the dry run first, then Submit.

export interface OrderFormProps {
  account: AccountHead | null;
  ui: TicketUi;
  /** What the search for the typed symbol found, or why it found nothing. */
  search: SymbolSearch;
  /** The instrument the typed symbol names exactly. */
  instrument: Instrument | null;
  /** The account takes no order: halted, or no session. */
  blocked: boolean;
  gate: SubmitGate;
  onEdit: (field: FieldName, value: string) => void;
  onPick: (symbol: string) => void;
  onSearchAgain: () => void;
  onDryRun: () => void;
  onAskSubmit: () => void;
}

const SIDES = [
  { value: "BUY", label: "Buy" },
  { value: "SELL", label: "Sell" },
];

const TYPES = [
  { value: "LIMIT", label: "Limit" },
  { value: "MARKET", label: "Market" },
];

export function OrderForm({ account, ui, search, instrument, blocked, gate, onEdit, onPick, onSearchAgain, onDryRun, onAskSubmit }: OrderFormProps) {
  const { fields } = ui;
  const market = fields.type === "MARKET";
  const locked = blocked || ui.sending !== null;
  const running = ui.dry.phase === "running";
  const pickable = instrument === null && search.phase === "found" ? search.items : [];
  return (
    <Card title="New order">
      <Stack gap={4}>
        <Grid min={200} gap={3}>
          <TextField
            label="Symbol"
            value={fields.symbol}
            onChange={(value) => onEdit("symbol", value)}
            icon="search"
            mono
            disabled={locked}
            placeholder="BTCUSDT"
            hint={instrument ? `${instrument.base} against ${instrument.quote}` : "Type part of a symbol or an asset, like BTC"}
          />
          <Stack gap={1}>
            <Text size="sm" weight="medium">Side</Text>
            <Segmented label="Side" value={fields.side} options={SIDES.map((option) => ({ ...option, disabled: locked }))} onChange={(value) => onEdit("side", value)} />
          </Stack>
          <Stack gap={1}>
            <Text size="sm" weight="medium">Order type</Text>
            <Segmented label="Order type" value={fields.type} options={TYPES.map((option) => ({ ...option, disabled: locked }))} onChange={(value) => onEdit("type", value)} />
          </Stack>
          <TextField
            label="Quantity"
            value={fields.qty}
            onChange={(value) => onEdit("qty", value)}
            inputMode="decimal"
            mono
            disabled={locked}
            suffix={instrument?.base}
            placeholder="0.00050"
            error={fieldError("qty", fields.qty) ?? undefined}
            hint={quantityHint(instrument)}
          />
          <TextField
            label="Limit price"
            value={market ? "" : fields.limit_price}
            onChange={(value) => onEdit("limit_price", value)}
            inputMode="decimal"
            mono
            disabled={locked || market}
            suffix={instrument?.quote}
            placeholder={market ? "Market order" : "96000.00"}
            error={market ? undefined : (fieldError("limit_price", fields.limit_price) ?? undefined)}
            hint={market ? "A market order has no limit price. It is valued at the best ask to buy, the best bid to sell." : priceHint(instrument)}
          />
          <TextField
            label="Client order id"
            value={ui.clientOrderId}
            onChange={() => undefined}
            readOnly
            mono
            hint="One id sends one order, ever."
          />
        </Grid>
        {search.phase === "searching" ? (
          <Stack direction="row" gap={2} align="center">
            <Spinner label="Searching the instruments" />
            <Text size="sm" tone="muted">Searching...</Text>
          </Stack>
        ) : null}
        {search.phase === "no-list" ? <Text size="sm" tone="muted" announce>This venue gives no list of symbols. Type the whole symbol; the dry run checks it.</Text> : null}
        {search.phase === "failed" ? (
          <Notice tone="warning" title="The symbol search did not work" action={{ label: "Try again", onPress: onSearchAgain }}>
            {search.error.message}
          </Notice>
        ) : null}
        {pickable.length > 0 ? (
          <RowList
            label="Matching instruments"
            items={pickable.map((item) => ({
              id: item.symbol,
              primary: <Text variant="mono" weight="medium">{item.symbol}</Text>,
              secondary: `${item.base} against ${item.quote}, ${item.kind}`,
              onPress: () => onPick(item.symbol),
              openLabel: "Use this symbol",
            }))}
          />
        ) : null}
        <Divider />
        <Stack gap={3}>
          <Stack direction="row" gap={2} wrap>
            <Button
              variant="secondary"
              icon="shield"
              label={running ? "Running the dry run..." : "Run dry run"}
              busy={running}
              disabled={blocked || account === null || !canDryRun(fields) || running || ui.sending !== null}
              onPress={onDryRun}
            />
            <Button variant="primary" icon="send" label="Submit order" popup="dialog" disabled={!gate.enabled} onPress={onAskSubmit} />
          </Stack>
          <Text size="sm" tone="muted">{gate.reason}</Text>
        </Stack>
      </Stack>
    </Card>
  );
}

import type {
  ConnectorAccount,
  ConnectorFill,
  ConnectorFillsPage,
  ConnectorOrders,
  ConnectorSnapshot,
} from "../../../api/types";

const NOW = new Date().toISOString();

export const ACCOUNT: ConnectorAccount = {
  key: "fake:main",
  connector: "fake",
  account: "main",
  environment: "SANDBOX",
  version: 1,
  fields: [
    {
      name: "api_key",
      present: true,
      secret: false,
      required: true,
      fingerprint: "***k-01",
      source: "store",
    },
  ],
  session: { present: true, expires_at: null },
  pending: null,
  authenticated_at: NOW,
  live_enabled: false,
  max_order_value: "1000",
  max_orders_per_day: null,
  max_notional_per_day: null,
  created_at: NOW,
  updated_at: NOW,
  halted: false,
};

export const ACCOUNT_HALTED: ConnectorAccount = {
  ...ACCOUNT,
  key: "fake:halted",
  account: "halted",
  environment: "LIVE",
  halted: true,
};

/** An account that is not signed in: a halt is a local file on the PC and needs no session. */
export const ACCOUNT_SIGNED_OUT: ConnectorAccount = {
  ...ACCOUNT,
  key: "fake:out",
  account: "out",
  session: { present: false, expires_at: null },
  authenticated_at: null,
};

/** The change document `connectors halt` answers (`vt.connectors.change.v1`). */
export function haltAnswer(account: ConnectorAccount, reason: string | null) {
  return {
    action: "halt",
    key: account.key,
    account: { ...account, halted: true },
    removed: false,
    canceled: false,
    client_order_id: null,
    reason,
  };
}

/** An `ok: false` envelope as the CLI answers it, with the message the person must read. */
export function commandFailure(code: string, message: string, problems: string[] = []) {
  return {
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({
      ok: false,
      schema: "vt.error.v1",
      error: { code, message, details: { problems } },
    }),
  };
}

export const SNAPSHOT: ConnectorSnapshot = {
  key: "fake:main",
  account_id: "main",
  environment: "SANDBOX",
  currency: "USD",
  cash: "16.96",
  equity: "8578.57",
  buying_power: "17157.14",
  positions: [
    {
      symbol: "ETHUSDT",
      qty: "19.75983",
      avg_price: "213.209568",
      market_price: "217.34",
      market_value: "4294.6223",
    },
  ],
  at: NOW,
};

export const ORDERS: ConnectorOrders = {
  key: "fake:main",
  open_orders: [
    {
      client_order_id: "o1",
      venue_order_id: "v1",
      symbol: "ETHUSDT",
      side: "BUY",
      type: "LIMIT",
      qty: "1",
      filled_qty: "0",
      avg_fill_price: null,
      limit_price: "2000",
      status: "NEW",
      updated_at: NOW,
      reject_reason: null,
    },
  ],
  history: [],
};

export const FILL: ConnectorFill = {
  fill_id: "f1",
  client_order_id: "o1",
  symbol: "ETHUSDT",
  side: "BUY",
  qty: "0.5",
  price: "2000",
  fee: "1",
  fee_currency: "USD",
  at: NOW,
};

export const FILLS_BASELINE: ConnectorFillsPage = {
  key: "fake:main",
  fills: [FILL],
  cursor: "c1",
};

export function okResponse<T>(data: T, schema = "vt.connectors.test.v1") {
  return {
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({ ok: true, schema, data }),
  };
}

export function forbiddenResponse(command: string) {
  const message = `'${command}' is not allowed from a phone (command)`;
  return {
    ok: false,
    status: 403,
    headers: { get: () => null },
    json: async () => ({
      error: {
        kind: "FORBIDDEN_COMMAND",
        message,
        details: { command, reason: "command" },
        problems: [],
        request_id: "q_test",
      },
    }),
  };
}

export const PAIRING = {
  scheme: "http",
  host: "127.0.0.1",
  port: 8765,
  token: "tok_test",
  deviceId: "d_test",
  deviceName: "Phone",
  serverName: "workstation",
  serverVersion: "0.1.0",
  homeLabel: "trading",
  pairedAt: "2026-11-22T00:00:00Z",
};

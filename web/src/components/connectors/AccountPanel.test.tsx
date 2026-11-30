import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AccountView, Descriptor } from "../../api/connectors";
import { setTransport, type Envelope, type Transport } from "../../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../lib/i18n";
import { en } from "../../locales/en";
import { vi as viMessages } from "../../locales/vi";
import { AccountPanel } from "./AccountPanel";

let calls: string[][] = [];
const transport: Transport = {
  async run(argv): Promise<Envelope> {
    calls.push(argv);
    return { ok: false, schema: "vt.error.v1", error: { code: "TEST", message: `not served: ${argv[1]}` } };
  },
  stream() { throw new Error("no streams here"); },
};

const ACCOUNT: AccountView = {
  key: "fake:a", connector: "fake", account: "a", environment: "SANDBOX", version: 2, fields: [],
  session: { present: false }, live_enabled: false, max_order_value: "1000", caps_currency: "USDT",
  created_at: "t", updated_at: "t", halted: false,
};
const CONNECTOR = { capabilities: { order_types: ["MARKET", "LIMIT"] } } as unknown as Descriptor;

function mount(account: AccountView, locale: Locale = "en") {
  localStorage.setItem(LOCALE_KEY, locale);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><I18nProvider><AccountPanel account={account} connector={CONNECTOR} onAuthenticate={() => {}} onRemoved={() => {}} /></I18nProvider></QueryClientProvider>);
}

function openEnable(messages: Record<string, string> = en) {
  fireEvent.click(screen.getByRole("button", { name: messages["connectors.enableLive"] }));
  return screen.getByRole("dialog");
}
const enableCalls = () => calls.filter((argv) => argv[1] === "enable");

describe("account panel: the caps currency", () => {
  beforeEach(() => { calls = []; setTransport(transport); });
  afterEach(() => { localStorage.clear(); setTransport(null); });

  it("shows the account's caps currency, and says when an older account has none", () => {
    const view = mount(ACCOUNT);
    expect(screen.getByTestId("caps-currency")).toHaveTextContent("caps in USDT");
    view.unmount();
    const { caps_currency: _gone, ...old } = ACCOUNT;
    mount({ ...old, version: 1 } as AccountView);
    expect(screen.getByTestId("caps-currency")).toHaveTextContent(en["connectors.capsCurrencyUnset"]);
    expect(screen.getByTestId("caps-currency")).not.toHaveTextContent("USD");
  });

  it("starts empty: no currency is prefilled from the account or a symbol", () => {
    mount(ACCOUNT);
    const dialog = openEnable();
    expect(within(dialog).getByLabelText(en["connectors.capsCurrency"])).toHaveValue("");
    expect(within(dialog).getByLabelText(en["connectors.maxOrderValue"])).toHaveValue("");
  });

  it("enables only with the account name, a decimal cap and a stated currency, and sends --caps-currency", async () => {
    mount(ACCOUNT);
    const dialog = openEnable();
    const enable = within(dialog).getByRole("button", { name: en["connectors.enable"] });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.accountName"]), { target: { value: "a" } });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.maxOrderValue"]), { target: { value: "1000.50" } });
    expect(enable).toBeDisabled();
    const currency = within(dialog).getByLabelText(en["connectors.capsCurrency"]);
    for (const bad of ["U", "US-D", "--live", "USD T", "ABCDEFGHIJK"]) {
      fireEvent.change(currency, { target: { value: bad } });
      expect(enable).toBeDisabled();
    }
    fireEvent.change(currency, { target: { value: "usdt" } });
    expect(currency).toHaveValue("USDT");
    expect(enable).toBeEnabled();
    fireEvent.click(enable);
    await act(async () => {});
    expect(enableCalls()).toEqual([["connectors", "enable", "fake:a", "--max-order-value=1000.50", "--caps-currency=USDT", "--json"]]);
  });

  it("a LIVE account still needs the typed name and both live risk flags", async () => {
    mount({ ...ACCOUNT, environment: "LIVE" });
    const dialog = openEnable();
    const enable = within(dialog).getByRole("button", { name: en["connectors.enable"] });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.maxOrderValue"]), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.capsCurrency"]), { target: { value: "VND" } });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.accountName"]), { target: { value: "b" } });
    expect(enable).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(en["connectors.accountName"]), { target: { value: "a" } });
    fireEvent.click(enable);
    await act(async () => {});
    expect(enableCalls()).toEqual([["connectors", "enable", "fake:a", "--max-order-value=5", "--caps-currency=VND", "--live", "--i-understand-live-risk", "--json"]]);
  });

  it("keeps the dialog open and shows the server's refusal", async () => {
    mount(ACCOUNT);
    const dialog = openEnable();
    fireEvent.change(within(dialog).getByLabelText(en["connectors.accountName"]), { target: { value: "a" } });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.maxOrderValue"]), { target: { value: "1" } });
    fireEvent.change(within(dialog).getByLabelText(en["connectors.capsCurrency"]), { target: { value: "USDT" } });
    fireEvent.click(within(dialog).getByRole("button", { name: en["connectors.enable"] }));
    expect(await within(dialog).findByText("not served: enable")).toBeInTheDocument();
  });

  it("clears what was typed when the form is opened again", () => {
    mount(ACCOUNT);
    let dialog = openEnable();
    fireEvent.change(within(dialog).getByLabelText(en["connectors.capsCurrency"]), { target: { value: "USDT" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /close/i }));
    dialog = openEnable();
    expect(within(dialog).getByLabelText(en["connectors.capsCurrency"])).toHaveValue("");
  });

  it("names the currency field in Vietnamese", () => {
    mount(ACCOUNT, "vi");
    expect(screen.getByTestId("caps-currency")).toHaveTextContent(viMessages["connectors.capsIn"].replace("{currency}", "USDT"));
    const dialog = openEnable(viMessages);
    expect(within(dialog).getByLabelText(viMessages["connectors.capsCurrency"])).toHaveValue("");
    expect(within(dialog).getByText(viMessages["connectors.capsCurrencyHelp"])).toBeInTheDocument();
  });
});

import { argv } from "../../../api/argv";
import { createHttpTransport } from "../../../api/http";
import { RemoteError } from "../../../api/errors";
import { CommandError } from "../../../api/errors";
import { haltAccount } from "../api";
import {
  ACCOUNT,
  ACCOUNT_HALTED,
  commandFailure,
  forbiddenResponse,
  haltAnswer,
  okResponse,
} from "./fixtures";

function transportFor(fetchFn: jest.Mock) {
  return createHttpTransport({
    baseUrl: "http://127.0.0.1:8765",
    getToken: () => "tok_test",
    fetchFn: fetchFn as unknown as typeof fetch,
  });
}

describe("connector argv (Spec 30 section 6.4, Spec 33 D11)", () => {
  it("builds the eight read commands and the one halt, each with -- before positionals", () => {
    const builders = Object.keys(argv)
      .filter((name) => name.startsWith("connectors"))
      .sort();

    expect(builders).toEqual([
      "connectorsAccount",
      "connectorsAccounts",
      "connectorsDoctor",
      "connectorsFills",
      "connectorsHalt",
      "connectorsInstruments",
      "connectorsList",
      "connectorsOrders",
      "connectorsShow",
    ]);

    expect(argv.connectorsList()).toEqual(["connectors", "list", "--json"]);
    expect(argv.connectorsShow("fake")).toEqual([
      "connectors",
      "show",
      "--json",
      "--",
      "fake",
    ]);
    expect(argv.connectorsOrders("fake:main", true)).toEqual([
      "connectors",
      "orders",
      "--open",
      "--json",
      "--",
      "fake:main",
    ]);
    expect(argv.connectorsFills("fake:main", "c1")).toEqual([
      "connectors",
      "fills",
      "--since",
      "c1",
      "--json",
      "--",
      "fake:main",
    ]);
  });
});

describe("remote allow-list refusal (Spec 30 section 4.2)", () => {
  it("surfaces the CommandForbidden shape when connectors submit is refused", async () => {
    const fetchFn = jest
      .fn()
      .mockResolvedValue(forbiddenResponse("connectors submit"));
    const transport = createHttpTransport({
      baseUrl: "http://127.0.0.1:8765",
      getToken: () => "tok_test",
      fetchFn: fetchFn as unknown as typeof fetch,
    });

    let refusal: unknown = null;
    try {
      await transport.run(["connectors", "submit", "--json", "--", "fake:main"]);
    } catch (err) {
      refusal = err;
    }

    expect(refusal).toBeInstanceOf(RemoteError);
    expect(refusal).toMatchObject({
      kind: "FORBIDDEN_COMMAND",
      status: 403,
      details: { command: "connectors submit", reason: "command" },
    });

    expect(fetchFn).toHaveBeenCalledTimes(1);
    const [url, init] = fetchFn.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8765/api/v1/cli");
    expect(JSON.parse(String(init.body))).toEqual({
      argv: ["connectors", "submit", "--json", "--", "fake:main"],
    });
  });
});

describe("haltAccount (Spec 30 section 13.2)", () => {
  it("sends one halt argv with the device's name and returns the change document", async () => {
    const reason = "halted from Work phone";
    const fetchFn = jest.fn().mockResolvedValue(okResponse(haltAnswer(ACCOUNT, reason)));

    const change = await haltAccount(transportFor(fetchFn), "fake:main", "Work phone");

    expect(fetchFn).toHaveBeenCalledTimes(1);
    const [url, init] = fetchFn.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8765/api/v1/cli");
    expect(JSON.parse(String(init.body))).toEqual({
      argv: ["connectors", "halt", "--reason", reason, "--", "fake:main"],
    });
    expect(change.action).toBe("halt");
    expect(change.key).toBe("fake:main");
    expect(change.account?.halted).toBe(true);
    expect(change.reason).toBe(reason);
  });

  it("treats an answer for another account or one that is not halted as a failure", async () => {
    const other = jest.fn().mockResolvedValue(okResponse(haltAnswer(ACCOUNT_HALTED, "x")));
    await expect(haltAccount(transportFor(other), "fake:main", "Phone")).rejects.toBeInstanceOf(
      CommandError
    );

    const notHalted = jest
      .fn()
      .mockResolvedValue(okResponse({ ...haltAnswer(ACCOUNT, "x"), account: ACCOUNT }));
    await expect(haltAccount(transportFor(notHalted), "fake:main", "Phone")).rejects.toBeInstanceOf(
      CommandError
    );

    const noAccount = jest
      .fn()
      .mockResolvedValue(okResponse({ ...haltAnswer(ACCOUNT, "x"), account: null }));
    await expect(haltAccount(transportFor(noAccount), "fake:main", "Phone")).rejects.toBeInstanceOf(
      CommandError
    );
  });

  it("keeps the CLI's message and problems when the halt fails", async () => {
    const fetchFn = jest
      .fn()
      .mockResolvedValue(commandFailure("CONNECTOR_NOT_FOUND", "no account 'fake:main'", ["a", "b"]));

    await expect(haltAccount(transportFor(fetchFn), "fake:main", "Phone")).rejects.toMatchObject({
      code: "CONNECTOR_NOT_FOUND",
      message: "no account 'fake:main'",
      problems: ["a", "b"],
    });
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });
});

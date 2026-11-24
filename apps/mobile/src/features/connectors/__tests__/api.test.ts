import { argv } from "../../../api/argv";
import { createHttpTransport } from "../../../api/http";
import { RemoteError } from "../../../api/errors";
import { forbiddenResponse } from "./fixtures";

describe("connector argv (Spec 30 section 6.4, Spec 33 D11)", () => {
  it("builds only the eight read commands, each with --json and -- before positionals", () => {
    const builders = Object.keys(argv)
      .filter((name) => name.startsWith("connectors"))
      .sort();

    expect(builders).toEqual([
      "connectorsAccount",
      "connectorsAccounts",
      "connectorsDoctor",
      "connectorsFills",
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

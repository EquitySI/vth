import { CommandError, RemoteError } from "../../../api/errors";
import type { Envelope, Transport } from "../../../api/transport";
import { isForbidden, listAlerts } from "../api";
import { countsOf, listOf, readyAlerts } from "./fixtures";

function fakeTransport(answer: (argv: string[]) => Envelope | Promise<Envelope>) {
  const run = jest.fn((argv: string[]) => Promise.resolve(answer(argv)));
  return { run, transport: { run, stream: jest.fn() } as unknown as Transport };
}

describe("alerts calls (Spec 30 section 14.8)", () => {
  it("lists with the argv of the query and returns the envelope's data", async () => {
    const data = listOf(readyAlerts(), { limit: 2 });
    const { run, transport } = fakeTransport(() => ({ ok: true, schema: "vt.alerts.list.v1", data }));
    await expect(listAlerts(transport, { unread: true, limit: 2, before: "al_1046" })).resolves.toEqual(data);
    expect(run).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledWith(["alerts", "list", "--unread", "--limit", "2", "--before", "al_1046"], undefined);
  });

  it("counts with --limit 0 and passes a signal on", async () => {
    const data = listOf(readyAlerts(), { limit: 0 });
    const { run, transport } = fakeTransport(() => ({ ok: true, schema: "vt.alerts.list.v1", data }));
    const controller = new AbortController();
    await listAlerts(transport, { unread: false, limit: 0 }, { signal: controller.signal });
    expect(run).toHaveBeenCalledWith(["alerts", "list", "--limit", "0"], { signal: controller.signal });
  });

  it("knows a refused command (403 FORBIDDEN_COMMAND) from any other failure", () => {
    const refused = new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403, { command: "alerts list" });
    expect(isForbidden(refused)).toBe(true);
    expect(isForbidden(new RemoteError("NETWORK", "down"))).toBe(false);
    expect(isForbidden(new CommandError("CONFIG_ERROR", "bad id"))).toBe(false);
    expect(countsOf(readyAlerts()).unread).toBe(5);
  });
});

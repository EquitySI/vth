import { CommandError, RemoteError } from "../../../api/errors";
import type { Envelope, Transport } from "../../../api/transport";
import { isAlertNotFound, isForbidden, listAlerts, readAlerts } from "../api";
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

  it("marks one alert read, or with through that alert and every older one", async () => {
    const data = { marked: 5, unread: 0, worst: null, newest: "al_1047" };
    const { run, transport } = fakeTransport(() => ({ ok: true, schema: "vt.alerts.read.v1", data }));
    await expect(readAlerts(transport, "al_1047", true)).resolves.toEqual(data);
    expect(run).toHaveBeenLastCalledWith(["alerts", "read", "--through", "--", "al_1047"], undefined);
    await readAlerts(transport, "al_1046", false);
    expect(run).toHaveBeenLastCalledWith(["alerts", "read", "--", "al_1046"], undefined);
  });

  it("throws the CLI's error for ALERT_NOT_FOUND and says so", async () => {
    const { transport } = fakeTransport(() => ({
      ok: false,
      schema: "vt.error.v1",
      error: { code: "ALERT_NOT_FOUND", message: "no alert al_1040: it was deleted or replaced by a newer alert", details: { id: "al_1040" } },
    }));
    const error = await readAlerts(transport, "al_1040", false).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(CommandError);
    expect(isAlertNotFound(error)).toBe(true);
    expect(isForbidden(error)).toBe(false);
  });

  it("knows a refused command (403 FORBIDDEN_COMMAND) from any other failure", () => {
    const refused = new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403, { command: "alerts list" });
    expect(isForbidden(refused)).toBe(true);
    expect(isForbidden(new RemoteError("NETWORK", "down"))).toBe(false);
    expect(isForbidden(new CommandError("CONFIG_ERROR", "bad id"))).toBe(false);
    expect(isAlertNotFound(refused)).toBe(false);
    expect(countsOf(readyAlerts()).unread).toBe(5);
  });
});

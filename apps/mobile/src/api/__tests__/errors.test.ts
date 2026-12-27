import { CERTIFICATE_MESSAGE, CommandError, RemoteError, errorViewOf, unwrap } from "../errors";

describe("errors (Spec 30 Section 6.3)", () => {
  it("keeps the CERTIFICATE text of Spec 30 section 5.9.4", () => {
    expect(CERTIFICATE_MESSAGE).toBe(
      "The PC presented a different certificate. If its addresses changed or its certificate was renewed, pair again."
    );
  });

  it("builds a CERTIFICATE RemoteError with a name, a kind and no status", () => {
    const error = new RemoteError("CERTIFICATE", CERTIFICATE_MESSAGE);
    expect(error).toBeInstanceOf(Error);
    expect(error.name).toBe("RemoteError");
    expect(error.kind).toBe("CERTIFICATE");
    expect(error.message).toBe(CERTIFICATE_MESSAGE);
    expect(error.status).toBe(0);
  });

  it("unwraps an ok envelope and throws a CommandError for a failed one", () => {
    expect(unwrap({ ok: true, schema: "s", data: 5 })).toBe(5);
    expect(() =>
      unwrap({ ok: false, schema: "s", error: { code: "X", message: "bad", details: { problems: ["p"] } } })
    ).toThrow(CommandError);
  });
});

describe("a failure as a screen shows it", () => {
  it("names the command by its path and never by its arguments", () => {
    expect(errorViewOf(new Error("x"), ["runs", "list", "--page-size", "5"]).command).toBe("runs list");
    expect(errorViewOf(new Error("x"), []).command).toBeNull();
  });

  it("keeps the CLI's message and problems, and offers a retry only where one can help", () => {
    expect(errorViewOf(new CommandError("STORE_ERROR", "The store is locked", ["wait and retry"]), ["bots", "list"])).toMatchObject({
      code: "STORE_ERROR",
      message: "The store is locked",
      problems: [{ field: "", message: "wait and retry" }],
      retryable: false,
    });
    expect(errorViewOf(new RemoteError("TIMEOUT", "request timed out"), ["bots", "list"])).toMatchObject({ code: "TIMEOUT", retryable: true });
  });
});

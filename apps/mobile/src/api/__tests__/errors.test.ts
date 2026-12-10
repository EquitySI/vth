import { CERTIFICATE_MESSAGE, CommandError, RemoteError, unwrap } from "../errors";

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

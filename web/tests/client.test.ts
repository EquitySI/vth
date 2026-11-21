import { describe, expect, it } from "vitest";
import { ApiError, errorText, unwrapEnvelope } from "../src/api/cli";

describe("unwrapEnvelope", () => {
  it("returns the data of a successful envelope", () => {
    expect(unwrapEnvelope<{ a: number }>({ ok: true, schema: "vt.x.v1", data: { a: 1 } })).toEqual({ a: 1 });
  });

  it("turns the CLI error shape into an ApiError with problems", () => {
    const envelope = {
      ok: false,
      schema: "vt.error.v1",
      error: { code: "PROFILE_INVALID", message: "profile is invalid", details: { problems: ["currency: is required"] } },
    };
    expect(() => unwrapEnvelope(envelope)).toThrowError(ApiError);
    try {
      unwrapEnvelope(envelope);
    } catch (e) {
      expect(e).toMatchObject({ kind: "PROFILE_INVALID", problems: ["currency: is required"] });
    }
  });

  it("formats problems for display", () => {
    const e = new ApiError("CONFIG_ERROR", "the request is not valid", ["dataset: field required"]);
    expect(errorText(e)).toBe("the request is not valid\n- dataset: field required");
  });
});

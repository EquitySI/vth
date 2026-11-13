import { describe, expect, it } from "vitest";
import { ApiError, errorText, unwrap } from "../src/api/client";

const reply = (over: object) => Promise.resolve({ response: new Response(null, { status: 422 }), ...over }) as never;

describe("unwrap", () => {
  it("returns the data", async () => {
    expect(await unwrap<{ a: number }>(reply({ data: { a: 1 } }))).toEqual({ a: 1 });
  });

  it("turns the server's one error shape into an ApiError with problems", async () => {
    const error = { error: { kind: "ProfileValidationError", message: "profile is invalid", problems: ["currency: is required"] } };
    await expect(unwrap(reply({ error }))).rejects.toMatchObject({
      kind: "ProfileValidationError",
      problems: ["currency: is required"],
    });
  });

  it("formats problems for display", () => {
    const e = new ApiError("ConfigError", "the request is not valid", ["dataset: field required"]);
    expect(errorText(e)).toBe("the request is not valid\n- dataset: field required");
  });
});

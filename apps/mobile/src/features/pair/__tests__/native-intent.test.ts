import { redirectSystemPath } from "../../../../app/+native-intent";
import { parsePairLink } from "../link";

describe("+native-intent redirectSystemPath", () => {
  it("rewrites vtpair:// URLs to /pair?link=<encoded>", () => {
    const rawUrl = "vtpair://192.168.1.5:8765?code=ABCDEFGH&name=workstation";
    const res = redirectSystemPath({
      path: rawUrl,
      initial: true,
    });
    expect(res).toBe(`/pair?link=${encodeURIComponent(rawUrl)}`);
  });

  it("handles case-insensitive scheme VTPAIR://", () => {
    const rawUrl = "VTPAIR://10.0.0.1:8765?code=ABCDEFGH";
    const res = redirectSystemPath({
      path: rawUrl,
      initial: false,
    });
    expect(res).toBe(`/pair?link=${encodeURIComponent(rawUrl)}`);
  });

  it("handles leading slash when passed by routing system", () => {
    const rawUrl = "/vtpair://10.0.0.1:8765?code=ABCDEFGH";
    const res = redirectSystemPath({
      path: rawUrl,
      initial: true,
    });
    expect(res).toBe(
      `/pair?link=${encodeURIComponent("vtpair://10.0.0.1:8765?code=ABCDEFGH")}`
    );
  });

  // A start from the launcher has no link: iOS and Android both hand over the root of the app's own scheme.
  it.each(["vtpair:///", "vtpair://", "VTPAIR:///", "/vtpair:///", " vtpair:/// "])(
    "sends a start with no link (%j) to the app's normal start",
    (path) => {
      expect(redirectSystemPath({ path, initial: true })).toBe("/");
      expect(redirectSystemPath({ path, initial: false })).toBe("/");
    }
  );

  it.each(["vtpair://not-a-pc", "vtpair:///pair", "vtpair:///?name=workstation", "vtpair://#x"])(
    "sends a broken link that carries something (%j) to Pair, which shows its error",
    (path) => {
      expect(parsePairLink(path)).toBeNull();
      expect(redirectSystemPath({ path, initial: true })).toBe(`/pair?link=${encodeURIComponent(path)}`);
      expect(redirectSystemPath({ path, initial: false })).toBe(`/pair?link=${encodeURIComponent(path)}`);
    }
  );

  it("leaves standard application paths unchanged", () => {
    expect(redirectSystemPath({ path: "/(tabs)", initial: true })).toBe("/(tabs)");
    expect(redirectSystemPath({ path: "/pair", initial: false })).toBe("/pair");
    expect(redirectSystemPath({ path: "/alphas/alpha1", initial: true })).toBe(
      "/alphas/alpha1"
    );
  });

  it("leaves non-vtpair external URLs unchanged", () => {
    expect(
      redirectSystemPath({ path: "https://example.com", initial: true })
    ).toBe("https://example.com");
  });
});

import {
  FINGERPRINT_HEX_LENGTH,
  fingerprintsMatch,
  formatFingerprint,
  hasPinnedFingerprint,
  normalizeFingerprint,
} from "../tls";

const FP = "0123456789abcdef".repeat(4);

describe("TLS fingerprint helpers (Spec 30 Section 5.9)", () => {
  it("accepts 64 lower-case hex characters", () => {
    expect(FINGERPRINT_HEX_LENGTH).toBe(64);
    expect(normalizeFingerprint(FP)).toBe(FP);
  });

  it("normalizes upper case, spaces and colons", () => {
    expect(normalizeFingerprint(FP.toUpperCase())).toBe(FP);
    expect(normalizeFingerprint(FP.match(/.{1,2}/g)!.join(":"))).toBe(FP);
    expect(normalizeFingerprint(FP.match(/.{1,8}/g)!.join(" "))).toBe(FP);
  });

  it("rejects a pin of the wrong length or alphabet", () => {
    expect(normalizeFingerprint(FP.slice(0, 63))).toBeNull();
    expect(normalizeFingerprint(`${FP}0`)).toBeNull();
    expect(normalizeFingerprint("g".repeat(64))).toBeNull();
    expect(normalizeFingerprint("")).toBeNull();
  });

  it("formats a pin in blocks of eight", () => {
    expect(formatFingerprint(FP)).toBe(FP.match(/.{1,8}/g)!.join(" "));
    expect(formatFingerprint("not-a-pin")).toBe("not-a-pin");
  });

  it("compares two pins only after normalization", () => {
    expect(fingerprintsMatch(FP, FP.toUpperCase())).toBe(true);
    expect(fingerprintsMatch(FP, FP.slice(0, 63))).toBe(false);
    expect(fingerprintsMatch("not-a-pin", "not-a-pin")).toBe(false);
  });

  it("only treats a valid https target as pinned", () => {
    expect(hasPinnedFingerprint("https", FP)).toBe(true);
    expect(hasPinnedFingerprint("http", FP)).toBe(false);
    expect(hasPinnedFingerprint("https", undefined)).toBe(false);
    expect(hasPinnedFingerprint("https", "nope")).toBe(false);
  });
});

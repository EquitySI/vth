/**
 * Certificate fingerprint helpers for the optional HTTPS pairing mode (Spec 30
 * Section 5.9). The server publishes the SHA-256 of its DER certificate as 64
 * lower-case hex characters; the app keeps that pin in the secure pairing store.
 */

export const FINGERPRINT_HEX_LENGTH = 64;

const FINGERPRINT_PATTERN = /^[0-9a-f]{64}$/;

/** Accept lower/upper case, spaces and colons; return the canonical pin or null. */
export function normalizeFingerprint(value: string): string | null {
  const cleaned = value.trim().toLowerCase().replace(/[\s:]/g, "");
  return FINGERPRINT_PATTERN.test(cleaned) ? cleaned : null;
}

/** Group a pin in blocks of eight characters so a human can compare it. */
export function formatFingerprint(value: string): string {
  const normalized = normalizeFingerprint(value);
  if (normalized === null) return value;
  return normalized.match(/.{1,8}/g)?.join(" ") ?? normalized;
}

/** Compare two pins after normalization. */
export function fingerprintsMatch(expected: string, actual: string): boolean {
  const left = normalizeFingerprint(expected);
  const right = normalizeFingerprint(actual);
  return left !== null && right !== null && left === right;
}

/** True when a target carries a usable TLS pin. */
export function hasPinnedFingerprint(
  scheme: "http" | "https",
  fp: string | undefined | null
): boolean {
  return scheme === "https" && fp != null && normalizeFingerprint(fp) !== null;
}

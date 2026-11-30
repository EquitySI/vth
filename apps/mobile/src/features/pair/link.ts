// Vector Trading Harness Mobile: vtpair:// link parser (Spec 30 Section 5.7 & Issue #51)

export interface ParsedPairLink {
  host: string;
  port: number;
  code: string;
  name: string;
  fp?: string;
}

export const INVALID_LINK_MESSAGE = "This is not a Vector Trading Harness pairing link";
export const UNSUPPORTED_TLS_MESSAGE =
  "This PC uses an encrypted connection this app version does not support; update the app.";

const CROCKFORD_ALPHABET = /^[0123456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$/;
const CONTROL_CHARS_REGEX = /[\u0000-\u001F\u007F-\u009F]/;
const HEX_64_REGEX = /^[0-9a-f]{64}$/;
const KEY_REGEX = /^[a-zA-Z0-9_]+$/;
const IPV4_REGEX = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
const REG_NAME_REGEX = /^[a-zA-Z0-9.-]+$/;

/**
 * Normalizes a pairing code according to Crockford Base32 rules (Spec 30 Section 3.4 step 2).
 * - Upper-case
 * - Remove dashes and whitespace
 * - Map I and L to 1, O to 0
 * - Result must be exactly 8 characters of 0123456789ABCDEFGHJKMNPQRSTVWXYZ
 */
export function normalizeCrockfordCode(code: string): string | null {
  const upper = code.toUpperCase().replace(/[-\s]/g, "");
  let mapped = "";
  for (let i = 0; i < upper.length; i++) {
    const ch = upper[i];
    if (ch === "I" || ch === "L") {
      mapped += "1";
    } else if (ch === "O") {
      mapped += "0";
    } else {
      mapped += ch;
    }
  }
  if (mapped.length !== 8) {
    return null;
  }
  if (!CROCKFORD_ALPHABET.test(mapped)) {
    return null;
  }
  return mapped;
}

/**
 * Validates whether an IPv4 string has valid octets (0-255).
 */
function isValidIPv4(host: string): boolean {
  const match = host.match(IPV4_REGEX);
  if (!match) return false;
  for (let i = 1; i <= 4; i++) {
    const octet = Number(match[i]);
    if (octet < 0 || octet > 255) return false;
  }
  return true;
}

/**
 * Validates whether an unbracketed IPv6 string is syntactically valid.
 */
function isValidIPv6(host: string): boolean {
  // Basic IPv6 check: only hex digits and colons, at least two colons
  if (!/^[0-9a-fA-F:]+$/.test(host)) return false;
  if (!host.includes(":")) return false;
  // Cannot have triple colons
  if (host.includes(":::")) return false;
  const parts = host.split("::");
  if (parts.length > 2) return false; // At most one '::' compression
  return true;
}

/**
 * Parses and validates a vtpair:// pairing link according to Spec 30 Section 5.7.
 * Returns ParsedPairLink on success or null if invalid.
 */
export function parsePairLink(url: string): ParsedPairLink | null {
  if (typeof url !== "string") return null;

  // Rule: link longer than 512 characters is invalid
  if (url.length > 512) return null;

  // Rule: fragment (#) is invalid
  if (url.includes("#")) return null;

  // Rule: scheme must match "vtpair://" without case
  if (!/^vtpair:\/\//i.test(url)) return null;

  const afterScheme = url.slice("vtpair://".length);

  // Rule: userinfo (@) is invalid
  if (afterScheme.includes("@")) return null;

  // Rule: query is required
  const queryIndex = afterScheme.indexOf("?");
  if (queryIndex === -1) return null;

  const authorityAndPath = afterScheme.slice(0, queryIndex);
  const queryString = afterScheme.slice(queryIndex + 1);

  if (!authorityAndPath || !queryString) return null;

  let authority: string;
  // Rule: path other than empty or "/" is invalid
  if (authorityAndPath.includes("/")) {
    const slashIndex = authorityAndPath.indexOf("/");
    const path = authorityAndPath.slice(slashIndex);
    if (path !== "/") return null;
    authority = authorityAndPath.slice(0, slashIndex);
  } else {
    authority = authorityAndPath;
  }

  if (!authority) return null;

  let host: string;
  let cleanHost: string;
  let portStr: string;

  // Parse authority into host and port
  if (authority.startsWith("[")) {
    // IPv6 in brackets
    const closingBracket = authority.indexOf("]");
    if (closingBracket === -1) return null;
    host = authority.slice(0, closingBracket + 1);
    cleanHost = authority.slice(1, closingBracket);
    if (!isValidIPv6(cleanHost)) return null;

    if (authority[closingBracket + 1] !== ":") return null;
    portStr = authority.slice(closingBracket + 2);
  } else {
    // IPv4 or reg-name (no brackets)
    const colonIndex = authority.lastIndexOf(":");
    if (colonIndex === -1) return null; // Port is required
    // If there's another colon, it's an unbracketed IPv6 address which is invalid
    if (authority.indexOf(":") !== colonIndex) return null;

    host = authority.slice(0, colonIndex);
    cleanHost = host;
    portStr = authority.slice(colonIndex + 1);

    if (!host) return null;
    if (!isValidIPv4(host) && !REG_NAME_REGEX.test(host)) {
      return null;
    }
  }

  // Validate port: 1*5DIGIT, value 1..65535
  if (!/^\d{1,5}$/.test(portStr)) return null;
  const port = parseInt(portStr, 10);
  if (port < 1 || port > 65535) return null;

  // Parse query parameters
  const params = queryString.split("&");
  const seenKeys = new Set<string>();
  let rawCode: string | null = null;
  let rawName: string | null = null;
  let rawFp: string | null = null;

  for (const param of params) {
    if (!param) return null; // Trailing/consecutive & is invalid
    const eqIndex = param.indexOf("=");
    if (eqIndex === -1) return null; // Param must have =

    const key = param.slice(0, eqIndex);
    const value = param.slice(eqIndex + 1);

    // Rule: key = 1*( ALPHA / DIGIT / "_" )
    if (!KEY_REGEX.test(key)) return null;

    // Rule: a key given twice is invalid
    if (seenKeys.has(key)) return null;
    seenKeys.add(key);

    if (key === "code") {
      rawCode = value;
    } else if (key === "name") {
      rawName = value;
    } else if (key === "fp") {
      rawFp = value;
    }
  }

  // Rule: code is required
  if (!rawCode) return null;

  let decodedCode: string;
  try {
    decodedCode = decodeURIComponent(rawCode);
  } catch {
    return null;
  }

  const normalizedCode = normalizeCrockfordCode(decodedCode);
  if (!normalizedCode) return null;

  // Handle name (optional, defaults to host)
  let name = cleanHost;
  if (rawName !== null) {
    try {
      name = decodeURIComponent(rawName);
    } catch {
      return null;
    }
    // Rule: at most 64 characters after decoding
    if (name.length > 64) return null;
    // Rule: a decoded name with control characters is invalid
    if (CONTROL_CHARS_REGEX.test(name)) return null;
  }

  // Handle fp (optional, reserved: 64 lowercase hex characters)
  let fp: string | undefined;
  if (rawFp !== null) {
    try {
      fp = decodeURIComponent(rawFp);
    } catch {
      return null;
    }
    if (!HEX_64_REGEX.test(fp)) return null;
  }

  return {
    host: cleanHost,
    port,
    code: normalizedCode,
    name,
    ...(fp ? { fp } : {}),
  };
}

// Vector Trading Harness Mobile: the address and the code of the Pair screen
// (Spec 30 sections 5.7 and 12.3). A link never gives the code: the person types it.

export interface ParsedPairLink {
  host: string;
  port: number;
  name: string;
  fp?: string;
}

/** The PC the address means. `host` is an IPv6 address without its brackets. */
export interface PairAddress {
  scheme: "http" | "https";
  host: string;
  port: number;
  /** The server name from an app link; null when the address was typed. */
  name: string | null;
  fp: string | null;
}

export type AddressErrorKind = "BAD_ADDRESS" | "HTTPS_NO_FP";

export type ParsedAddress =
  | { ok: true; target: PairAddress }
  | { ok: false; kind: AddressErrorKind };

const CODE_LENGTH = 8;
const CROCKFORD_ALPHABET = /^[0123456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$/;
const CONTROL_CHARS_REGEX = /[\u0000-\u001F\u007F-\u009F]/;
const HEX_64_REGEX = /^[0-9a-f]{64}$/;
const KEY_REGEX = /^[a-zA-Z0-9_]+$/;
const IPV4_REGEX = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
const REG_NAME_REGEX = /^[a-zA-Z0-9.-]{1,253}$/;
const HTTP_LINK_REGEX = /^([Hh][Tt][Tt][Pp][Ss]?):\/\/([^/?#]+)(?:\/|\/pair\/?)?$/;

/** Upper case, and I and L read as 1 and O as 0 (Crockford decoding). */
function crockford(text: string): string {
  return text.toUpperCase().replace(/[IL]/g, "1").replace(/O/g, "0");
}

/**
 * Normalizes a pairing code according to Crockford Base32 rules (Spec 30 Section 3.4 step 2).
 * - Upper-case
 * - Remove dashes and whitespace
 * - Map I and L to 1, O to 0
 * - Result must be exactly 8 characters of 0123456789ABCDEFGHJKMNPQRSTVWXYZ
 */
export function normalizeCrockfordCode(code: string): string | null {
  const mapped = crockford(code.replace(/[-\s]/g, ""));
  return CROCKFORD_ALPHABET.test(mapped) ? mapped : null;
}

/** What the code field shows while typing: `ABCD-EFGH`, the dash after the fourth character. */
export function formatCodeInput(text: string): string {
  const characters = crockford(text.replace(/[^0-9a-zA-Z]/g, "")).slice(0, CODE_LENGTH);
  return characters.length > 4
    ? `${characters.slice(0, 4)}-${characters.slice(4)}`
    : characters;
}

/** `host:port` as it is shown: an IPv6 address is in brackets. */
export function formatHostPort(host: string, port: number): string {
  return `${host.includes(":") ? `[${host}]` : host}:${port}`;
}

function isValidIPv4(host: string): boolean {
  const match = host.match(IPV4_REGEX);
  return match !== null && match.slice(1).every((octet) => Number(octet) <= 255);
}

/** Whether an unbracketed string is an IPv6 address: eight groups, `::` standing for zeros. */
function isValidIPv6(host: string): boolean {
  if (!/^[0-9a-fA-F:]+$/.test(host) || host.includes(":::")) return false;
  const halves = host.split("::");
  if (halves.length > 2) return false;
  const groups = halves.flatMap((half) => (half === "" ? [] : half.split(":")));
  if (!groups.every((group) => /^[0-9a-fA-F]{1,4}$/.test(group))) return false;
  return halves.length === 2 ? groups.length <= 7 : groups.length === 8;
}

/** `[IPv6]:port`, `IPv4:port` or `name:port`; null for anything else. */
function parseHostPort(authority: string): { host: string; port: number } | null {
  const bracketed = authority.match(/^\[([^\]]*)\]:(\d{1,5})$/);
  const plain = authority.match(/^([^:[\]]+):(\d{1,5})$/);
  const found = bracketed ?? plain;
  if (!found) return null;

  const host = found[1];
  const port = Number(found[2]);
  if (port < 1 || port > 65535) return null;

  if (bracketed) {
    return isValidIPv6(host) ? { host, port } : null;
  }
  // Digits and dots that are not an IPv4 address are not a host name either.
  if (/^[\d.]+$/.test(host)) {
    return isValidIPv4(host) ? { host, port } : null;
  }
  return REG_NAME_REGEX.test(host) ? { host, port } : null;
}

function decode(value: string): string | null {
  try {
    return decodeURIComponent(value);
  } catch {
    return null;
  }
}

/**
 * Parses and validates a vtpair:// app link (Spec 30 Section 5.7).
 * A `code` key (an older PC writes one) is ignored.
 * Returns ParsedPairLink on success or null if invalid.
 */
export function parsePairLink(url: string): ParsedPairLink | null {
  if (typeof url !== "string" || url.length > 512) return null;
  if (url.includes("#") || !/^vtpair:\/\//i.test(url)) return null;

  const afterScheme = url.slice("vtpair://".length);
  const queryIndex = afterScheme.indexOf("?");
  const authorityAndPath = queryIndex === -1 ? afterScheme : afterScheme.slice(0, queryIndex);
  const query = queryIndex === -1 ? null : afterScheme.slice(queryIndex + 1);
  if (query === "") return null;

  // Userinfo and a path other than empty or "/" are refused by the host rules.
  const authority = authorityAndPath.endsWith("/")
    ? authorityAndPath.slice(0, -1)
    : authorityAndPath;
  const where = parseHostPort(authority);
  if (!where) return null;

  const params = new Map<string, string>();
  for (const param of query === null ? [] : query.split("&")) {
    const eqIndex = param.indexOf("=");
    // An empty param (`&&`) or one without "=" is invalid.
    if (eqIndex === -1) return null;
    const key = param.slice(0, eqIndex);
    if (!KEY_REGEX.test(key) || params.has(key)) return null;
    params.set(key, param.slice(eqIndex + 1));
  }

  let name = where.host;
  const rawName = params.get("name");
  if (rawName !== undefined) {
    const decoded = decode(rawName);
    if (decoded === null || decoded.length > 64 || CONTROL_CHARS_REGEX.test(decoded)) {
      return null;
    }
    name = decoded;
  }

  const rawFp = params.get("fp");
  if (rawFp === undefined) {
    return { host: where.host, port: where.port, name };
  }
  const fp = decode(rawFp);
  if (fp === null || !HEX_64_REGEX.test(fp)) return null;
  return { host: where.host, port: where.port, name, fp };
}

/** The address table of Spec 30 section 12.3: what the Pair screen accepts, typed or prefilled. */
export function parseAddress(typed: string): ParsedAddress {
  const text = typed.trim();
  const bad: ParsedAddress = { ok: false, kind: "BAD_ADDRESS" };

  if (/^vtpair:\/\//i.test(text)) {
    const link = parsePairLink(text);
    if (!link) return bad;
    return {
      ok: true,
      target: {
        scheme: link.fp ? "https" : "http",
        host: link.host,
        port: link.port,
        name: link.name,
        fp: link.fp ?? null,
      },
    };
  }

  const web = text.match(HTTP_LINK_REGEX);
  const where = parseHostPort(web ? web[2] : text);
  if (!where) return bad;
  // A typed HTTPS address has no fingerprint, so nothing is sent to it (Spec 30 section 5.9.2).
  if (web && web[1].toLowerCase() === "https") {
    return { ok: false, kind: "HTTPS_NO_FP" };
  }
  return { ok: true, target: { scheme: "http", ...where, name: null, fp: null } };
}

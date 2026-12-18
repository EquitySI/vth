import type { IsoTime } from "./common";
import type { ViewedFrom } from "./workers";

// The data of the Devices screen (S-29, Spec 30 section 12.7) and the Pair screen (S-30, section 12.8).
// Field names and types are the schemas': vt.remote.status.v1, vt.remote.devices.v1 (with idle_expires),
// vt.remote.pair.v2, vt.remote.revoke.v1, and the body of POST /api/v1/remote/pair.
//
// The links and addresses are strings the server writes: `<scheme>://<host>:<port>` and, for the pair
// link, the same with `/pair`. The mock data in this design writes them without the scheme.

/** The address class of Spec 30 section 5.2 as the server reports it. */
export type NetworkClass = "loopback" | "vpn" | "lan" | "public" | "any";

/** `vth remote status` (vt.remote.status.v1), the part the Devices screen reads. */
export interface RemoteStatus {
  running: boolean;
  /** Null when no server runs. */
  server: {
    host: string;
    port: number;
    name: string;
    url: string;
    network: NetworkClass;
    /** The certificate fingerprint of a TLS server, else absent. */
    fp?: string | null;
  } | null;
  devices: { active: number; revoked: number };
  pending_codes: number;
}

/** Where a paired device runs. `laptop` and `desktop` come with the DIST-02 migration of `remote.sqlite3` (today the
 * store's CHECK allows ios and android only). */
export type DevicePlatform = "ios" | "android" | "laptop" | "desktop";

/** What a paired device may do: `mobile` (a phone, today's only scope) or `operator` (a laptop or the desktop app,
 * DIST-02). The scope `worker` is a worker link, listed under Workers, never here. */
export type RemoteScope = "mobile" | "operator";

/** The kind of device a new code is made for: it picks the scope the code grants and how the device uses it. */
export type PairKind = "laptop" | "phone" | "desktop";

/** One row of `vth remote devices` (vt.remote.devices.v1). */
export interface RemoteDevice {
  id: string;
  name: string;
  platform: DevicePlatform;
  /** Left out by a store from before DIST-02, where every device is a phone with the scope mobile. */
  scope?: RemoteScope | undefined;
  label: string | null;
  created: IsoTime;
  last_seen: IsoTime;
  last_ip: string;
  revoked: boolean;
  revoked_at: IsoTime | null;
  /** `last_seen` plus 90 days, or null for a revoked device. */
  idle_expires: IsoTime | null;
}

/** `vth remote pair --ttl 300` (vt.remote.pair.v2). */
export interface PairCodeResult {
  /** Shown ABCD-EFGH; in this answer only, never stored in clear. */
  code: string;
  /** The short link: it carries no code and no token. */
  link: string;
  app_link: string;
  host: string;
  port: number;
  scheme: "http" | "https";
  fp: string | null;
  name: string;
  network: NetworkClass;
  created: IsoTime;
  expires: IsoTime;
  ttl_seconds: number;
  label: string | null;
  server_running: boolean;
  /** Earlier unused codes this call ended. */
  replaced: number;
  /** The kind the code is for, and the scope it grants. GAP: `remote pair` has no kind today; DIST-02/DIST-03 need
   * ["remote", "pair", "--ttl", "300", "--kind", "laptop"]. Left out: a phone, scope mobile. */
  kind?: PairKind | undefined;
  scope?: RemoteScope | undefined;
}

/** `remote pair` refused to make a code: wrong codes were typed too often, or codes were made too often (429 with
 * details.retry_after). The device side's lock of Spec 30 section 3.5, shown on the main while it lasts. */
export class PairCodeLimited extends Error {
  readonly retryAfter: number;
  constructor(message: string, retryAfter: number) {
    super(message);
    this.name = "PairCodeLimited";
    this.retryAfter = retryAfter;
  }
}

/** `vth remote revoke ID` (vt.remote.revoke.v1). */
export interface RevokeResult {
  revoked: string[];
  already_revoked: string[];
}

/** What the Devices screen shows: `DevicesView` of Spec 30 section 12.7. */
export interface DevicesData {
  server: {
    running: boolean;
    name: string | null;
    url: string | null;
    network: NetworkClass | null;
    fp: string | null;
  };
  code: {
    code: string;
    link: string;
    app_link: string;
    expires: IsoTime;
    seconds_left: number;
    // `ttl_seconds` and `replaced` are of `remote pair` (`vt.remote.pair.v2`, Spec 30 section 12): the length
    // of the code's life for the countdown bar, and how many earlier codes no longer work.
    ttl_seconds: number;
    replaced: number;
    kind: PairKind;
  } | null;
  devices: RemoteDevice[];
  /** Paired while the code was shown. */
  just_paired: { id: string; name: string; last_ip: string } | null;
  /** Who looks: the main at its own console, or a remote that sees the list read only (UX-10). Left out: the main. */
  viewed?: ViewedFrom | undefined;
}

export interface DevicesApi {
  /** ["remote", "status"] */
  status(signal?: AbortSignal): Promise<RemoteStatus>;
  /** ["remote", "devices"]; read every 2 s while a code is shown. */
  devices(signal?: AbortSignal): Promise<RemoteDevice[]>;
  /** ["remote", "pair", "--ttl", "300", "--kind", KIND]; ends every earlier unused code. Refused with
   * `PairCodeLimited` while the pairing is locked. Left out, the kind is a phone. */
  createCode(kind?: PairKind, signal?: AbortSignal): Promise<PairCodeResult>;
  /** ["remote", "revoke", ID] */
  revoke(id: string, signal?: AbortSignal): Promise<RevokeResult>;
  // GAP: no command renames a device. Spec 30 section 5.6 has remote pair, devices, revoke and status
  // only; the Devices screen offers Rename, so it needs ["remote", "rename", ID, "--name", NAME]
  // (vt.remote.rename.v1) answering the changed device row.
  rename(id: string, name: string, signal?: AbortSignal): Promise<RemoteDevice>;
}

// ---- the Pair screen (S-30) ----

export type PairErrorKind =
  | "BAD_ADDRESS"
  | "HTTPS_NO_FP"
  | "PAIR_CODE_INVALID"
  | "PAIR_RATE_LIMITED"
  | "NETWORK"
  | "TIMEOUT"
  | "VALIDATION";

export type AddressClass = "loopback" | "vpn" | "lan" | "name" | "public";

export interface PairTarget {
  scheme: "http" | "https";
  host: string;
  port: number;
  /** The server name from the app link, or null when the address was typed. */
  name: string | null;
  fp: string | null;
  address_class: AddressClass;
}

/** POST /api/v1/remote/pair. `code` is the 8 characters, upper case, without the dash. */
export interface PairRequest {
  target: PairTarget;
  code: string;
  device_name: string;
  platform: DevicePlatform;
}

/** The 200 answer of POST /api/v1/remote/pair. The token is stored by the app and never shown. */
export interface PairResult {
  device_id: string;
  token: string;
  scope: "mobile";
  server: { name: string; version: string; home_label: string };
}

/** The error of POST /api/v1/remote/pair: 401 PAIR_CODE_INVALID, 429 PAIR_RATE_LIMITED (details.retry_after
 * seconds), 422 ConfigError (VALIDATION, the server's message), or a transport failure (NETWORK, TIMEOUT). */
export class PairError extends Error {
  readonly kind: PairErrorKind;
  /** The seconds of the lock, for PAIR_RATE_LIMITED. */
  readonly retryAfter: number | null;
  constructor(kind: PairErrorKind, message: string, retryAfter: number | null = null) {
    super(message);
    this.name = "PairError";
    this.kind = kind;
    this.retryAfter = retryAfter;
  }
}

export interface PairApi {
  pair(request: PairRequest, signal?: AbortSignal): Promise<PairResult>;
}

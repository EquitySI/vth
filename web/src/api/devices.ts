/** The five `vth remote` commands the Devices screen uses (Spec 30 section 12.5): the gateway runs them in local mode only. */
import type { IsoTime } from "../design/contract/common";
import { PairCodeLimited, type DevicesApi, type PairCodeResult, type PairKind, type RemoteDevice, type RemoteStatus, type RevokeResult } from "../design/contract/devices";
import { ApiError, run } from "./cli";
import { isDesktop } from "./desktop";
import { asScreenError, viewed } from "./settings";

/** How long a pairing code lives, in seconds (Spec 30 section 12.7). */
export const PAIR_TTL_SECONDS = 300;

/** `vth remote status` (vt.remote.status.v1). */
export const remoteStatus = () => run<RemoteStatus>(["remote", "status"]);

/** `vth remote devices` (vt.remote.devices.v1): every device, newest first. */
export const remoteDevices = async (): Promise<RemoteDevice[]> => (await run<{ items: RemoteDevice[] }>(["remote", "devices"])).items;

/** `vth remote pair --ttl 300` (vt.remote.pair.v2): a new code; it ends every earlier unused one. A laptop's browser
 * and the desktop app get a code of the scope `operator` (`--scope operator`); a phone one of the scope `mobile`. */
export const remotePair = async (kind: PairKind = "phone"): Promise<PairCodeResult> => {
  const scope = kind === "phone" ? [] : ["--scope", "operator"];
  try {
    const result = await run<PairCodeResult>(["remote", "pair", "--ttl", PAIR_TTL_SECONDS, ...scope]);
    return { ...result, kind, scope: kind === "phone" ? "mobile" : "operator" };
  } catch (error) {
    throw pairError(error);
  }
};

/** `remote pair` makes a few codes a minute at most: its `PAIR_RATE_LIMITED` refusal, with the seconds to wait. */
export function pairError(error: unknown): unknown {
  if (error instanceof ApiError && error.kind === "PAIR_RATE_LIMITED") {
    const wait = /try again in (\d+) s/.exec(error.message);
    return new PairCodeLimited(error.message, wait ? Number(wait[1]) : 60);
  }
  return error;
}

/** `vth remote rename ID --name NAME` (vt.remote.rename.v1): the device row as it is now. */
export const remoteRename = (id: string, name: string) => run<RemoteDevice>(["remote", "rename", id, "--name", name]);

/** `vth remote revoke ID` (vt.remote.revoke.v1). */
export const remoteRevoke = (id: string) => run<RevokeResult>(["remote", "revoke", id]);

/** The calls of the screen's contract, over the four commands; a failure reaches the screen with the CLI's message. A
 * command cannot be cancelled, so the screen's abort signal only stops it from using the answer. */
export const devicesApi: DevicesApi = {
  status: () => viewed(remoteStatus, "remote status"),
  devices: () => viewed(remoteDevices, "remote devices"),
  // The wait of a rate-limited pairing reaches the screen as it is: the screen counts it down.
  createCode: (kind) =>
    remotePair(kind).catch((error: unknown) => {
      throw error instanceof PairCodeLimited ? error : asScreenError(error, "remote pair");
    }),
  revoke: (id) => viewed(() => remoteRevoke(id), "remote revoke"),
  rename: (id, name) => viewed(() => remoteRename(id, name), "remote rename"),
};

// -- this desktop app as a remote of a main (DIST-07) --------------------------------------------------------------
//
// The desktop app never hosts a main in version 1: it runs `vth` on this computer, or, once paired with a main, sends
// every command to that main as a device of the platform `desktop` and the scope `operator`. The pairing takes the
// main's address, its certificate fingerprint and a code made at the main's own console (`vth remote pair --scope
// operator`). The app keeps the main's token in its own config folder: no call here ever returns it.

/** What the app says of its pairing: the main it is a remote of, never the token. */
export interface DesktopRemote {
  paired: boolean;
  url: string | null;
  fingerprint: string | null;
  device_id: string | null;
  scope: string | null;
  main_name: string | null;
  main_version: string | null;
  /** Unix seconds. */
  paired_at: number | null;
}

export interface DesktopPairRequest {
  /** `https://HOST:PORT` as the main's console shows it; `host:port` is taken as https. */
  address: string;
  /** The 64 hex digits of the main's certificate, with or without colons. */
  fingerprint: string;
  /** The code shown ABCD-EFGH. */
  code: string;
  /** What the main lists this computer as. */
  deviceName: string;
}

export const NOT_PAIRED: DesktopRemote = {
  paired: false,
  url: null,
  fingerprint: null,
  device_id: null,
  scope: null,
  main_name: null,
  main_version: null,
  paired_at: null,
};

/** A range of vth versions as the main writes it: `0.1.0` to `0.1.x`. */
export interface VersionSpan {
  min: string;
  max: string;
}

/** Which side must update: `remote` (this app) or `main`; each side's version and the range the other side takes. */
export interface DesktopSkew {
  side: "remote" | "main";
  remote_version: string;
  main_version: string;
  needs: VersionSpan;
}

/** The app's link to the main it is paired with (UX11-26), read from the main's answers: its `/remote/me` check
 * (`remote_check`) and every command the app sends there. */
export interface DesktopLink {
  /** The main answered the last call and took this app. */
  linked: boolean;
  /** The main's last answer since the app started; what the page shows is as of then. */
  last_contact: IsoTime | null;
  /** Why the last call failed: the main's error kind (`DEVICE_REVOKED`, `UNAUTHORIZED`, `VERSION_MISMATCH`) or
   * `UNREACHABLE` when the main did not answer, with its words. */
  last_error: { code: string; message: string } | null;
  /** A 409 `VERSION_MISMATCH`, or this app's version outside the range the main accepts. */
  skew: DesktopSkew | null;
  /** A 401 `DEVICE_REVOKED`: when the main's console revoked this app. */
  revoked_at: IsoTime | null;
}

export const NO_LINK: DesktopLink = { linked: false, last_contact: null, last_error: null, skew: null, revoked_at: null };

/** What `remote_status` and `remote_check` answer: the pairing and its link, `last_contact` in Unix seconds. */
type RemoteAnswer = DesktopRemote & Partial<Omit<DesktopLink, "last_contact"> & { last_contact: number | null }>;

/** The pairing and its link as the page reads them; an answer without the link fields reads as no link. */
export function desktopLinkOf(answer: RemoteAnswer): { remote: DesktopRemote; link: DesktopLink } {
  const { linked, last_contact, last_error, skew, revoked_at, ...remote } = answer;
  if (!remote.paired) {
    return { remote, link: NO_LINK };
  }
  return {
    remote,
    link: {
      linked: linked ?? false,
      last_contact: typeof last_contact === "number" ? new Date(last_contact * 1000).toISOString() : null,
      last_error: last_error ?? null,
      skew: skew ?? null,
      revoked_at: revoked_at ?? null,
    },
  };
}

async function invokeApp<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(command, args);
}

/** The desktop app's pairing calls; in a browser the app is not there and nothing is paired. */
export const desktopRemote = {
  async status(): Promise<DesktopRemote> {
    return isDesktop() ? invokeApp<DesktopRemote>("remote_status") : NOT_PAIRED;
  },
  pair(request: DesktopPairRequest): Promise<DesktopRemote> {
    return invokeApp<DesktopRemote>("remote_pair", {
      address: request.address,
      fingerprint: request.fingerprint,
      code: request.code,
      deviceName: request.deviceName,
    });
  },
  unpair(): Promise<{ unpaired: boolean; main_confirmed: boolean | null }> {
    return invokeApp("remote_unpair");
  },
  /** One `/api/v1/remote/me` call to the paired main; not paired, or in a browser, nothing is dialed. */
  async check(): Promise<{ remote: DesktopRemote; link: DesktopLink }> {
    return isDesktop() ? desktopLinkOf(await invokeApp<RemoteAnswer>("remote_check")) : { remote: NOT_PAIRED, link: NO_LINK };
  },
};

/**
 * Update logic of the Settings screen, in two flows that share nothing but this file:
 *
 * 1. The phone app: the newest GitHub release (and an OTA update when `expo-updates` is enabled),
 *    installed through the Android package installer or opened in the browser.
 * 2. The paired PC: `update check` and `update install` sent to the server.
 *
 * Nothing here holds React state or translated text: results are codes that the screen
 * translates while rendering, so a locale change never restarts a request.
 */
import { Platform } from "react-native";
import * as Application from "expo-application";
import Constants from "expo-constants";
import * as Linking from "expo-linking";
import type { CliEvent, Transport } from "../../api/transport";
import { CommandError, RemoteError, unwrap } from "../../api/errors";

// ---------------------------------------------------------------------------------------------
// Versions
// ---------------------------------------------------------------------------------------------

interface Version {
  core: number[];
  pre: string[];
}

const VERSION_PATTERN =
  /^(?:mobile-)?v?(\d+(?:\.\d+)*)(?:(?:-|\.(?=dev)|(?=a|b|rc|dev))([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?$/i;

function parseVersion(text: string): Version | null {
  const found = VERSION_PATTERN.exec(text.trim());
  if (!found) return null;
  const core = found[1].split(".").map(Number);
  while (core.length > 1 && core[core.length - 1] === 0) core.pop();
  return { core, pre: (found[2] || "").match(/\d+|[A-Za-z-]+/g) || [] };
}

/** SemVer precedence of one pre-release identifier: `dev`, then numbers, then words. */
function compareIdentifiers(left: string, right: string): number {
  const rank = (part: string) => (/^\d+$/.test(part) ? 1 : part.toLowerCase() === "dev" ? 0 : 2);
  if (rank(left) !== rank(right)) return Math.sign(rank(left) - rank(right));
  if (rank(left) === 1) return Math.sign(Number(left) - Number(right));
  const a = left.toLowerCase();
  const b = right.toLowerCase();
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * -1, 0 or 1 as `left` is older than, equal to or newer than `right`; null when either is not a
 * version. Accepts `v1.2.3`, `mobile-v1.2.3`, `1.2.3-rc.1` and `1.2.3rc1`.
 */
export function compareVersions(left: string, right: string): -1 | 0 | 1 | null {
  const a = parseVersion(left);
  const b = parseVersion(right);
  if (!a || !b) return null;
  for (let i = 0; i < Math.max(a.core.length, b.core.length); i += 1) {
    const diff = (a.core[i] || 0) - (b.core[i] || 0);
    if (diff !== 0) return diff < 0 ? -1 : 1;
  }
  // A final release is newer than each of its pre-releases.
  if (!a.pre.length || !b.pre.length) {
    if (a.pre.length === b.pre.length) return 0;
    return a.pre.length ? -1 : 1;
  }
  for (let i = 0; i < Math.min(a.pre.length, b.pre.length); i += 1) {
    const diff = compareIdentifiers(a.pre[i], b.pre[i]);
    if (diff !== 0) return diff < 0 ? -1 : 1;
  }
  const diff = a.pre.length - b.pre.length;
  return diff === 0 ? 0 : diff < 0 ? -1 : 1;
}

// ---------------------------------------------------------------------------------------------
// Trusted addresses and checksums
// ---------------------------------------------------------------------------------------------

export const REPOSITORY = "EquitySI/vth-oss";
export const LATEST_RELEASE_API = `https://api.github.com/repos/${REPOSITORY}/releases/latest`;
export const RELEASES_PAGE_URL = `https://github.com/${REPOSITORY}/releases/latest`;
/** Asset names of the mobile release workflow. */
export const APK_ASSET_NAME = "vectortrading-android-apk.apk"; // kept name (Spec 36)
export const CHECKSUMS_ASSET_NAME = "SHA256SUMS-mobile.txt";

const ASSET_PATH_PREFIX = `/${REPOSITORY}/releases/download/`;
const RELEASE_PAGE_PREFIX = `/${REPOSITORY}/releases/`;
/** These hosts serve every repository, so they are accepted only as a redirect target. */
const CDN_HOSTS = ["objects.githubusercontent.com", "release-assets.githubusercontent.com"];

/** Host and path of a plain HTTPS URL: no port, no credentials, no path tricks. */
function parseHttps(url: string): { host: string; path: string } | null {
  // Parsed by hand: a URL parser would normalise away what must be rejected.
  if (/[\s\\\u0000-\u001f\u007f]/.test(url)) return null;
  const found = /^https:\/\/([^/?#]+)(\/[^?#]*)?(?:[?#].*)?$/.exec(url);
  if (!found || /[@:%]/.test(found[1])) return null;
  const path = found[2] || "/";
  for (const segment of path.split("/")) {
    let decoded: string;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      return null;
    }
    if (decoded === "." || decoded === ".." || /[/\\]/.test(decoded)) return null;
  }
  return { host: found[1].toLowerCase(), path };
}

/** Whether a download may use `url`. `redirected` also allows GitHub's asset hosts. */
export function isTrustedAssetUrl(url: string, options?: { redirected?: boolean }): boolean {
  const parsed = parseHttps(url);
  if (!parsed) return false;
  if (parsed.host === "github.com") return parsed.path.startsWith(ASSET_PATH_PREFIX);
  return Boolean(options?.redirected) && CDN_HOSTS.includes(parsed.host);
}

/** Whether `url` is a release page of this project. */
export function isTrustedReleasePageUrl(url: string): boolean {
  const parsed = parseHttps(url);
  return Boolean(
    parsed && parsed.host === "github.com" && parsed.path.startsWith(RELEASE_PAGE_PREFIX)
  );
}

/** The lowercase digest of `name` in a `sha256sum` listing, or null when it has no entry. */
export function parseChecksum(listing: string, name: string): string | null {
  for (const line of listing.split(/\r?\n/)) {
    const found = /^([0-9a-fA-F]{64})\s+(.+)$/.exec(line.trim());
    if (found && found[2].replace(/^\*/, "").replace(/^\.\//, "") === name) {
      return found[1].toLowerCase();
    }
  }
  return null;
}

// ---------------------------------------------------------------------------------------------
// Phone app: check
// ---------------------------------------------------------------------------------------------

const REQUEST_TIMEOUT_MS = 15000;
const APK_DOWNLOAD_TIMEOUT_MS = 10 * 60 * 1000;

export type ReleaseState =
  | "update_available"
  | "up_to_date"
  | "no_release"
  | "rate_limited"
  | "offline"
  | "error";

export type OtaState = "available" | "none" | "disabled" | "error";

export interface ReleaseAsset {
  name: string;
  url: string;
}

export interface ReleaseCheck {
  release: ReleaseState;
  latestVersion: string | null;
  /** Always a trusted page of this project. */
  releaseUrl: string;
  notes: string;
  /** Only assets with a trusted download URL are kept. */
  apk: ReleaseAsset | null;
  checksums: ReleaseAsset | null;
}

export interface AppUpdateCheck extends ReleaseCheck {
  currentVersion: string;
  ota: OtaState;
}

/** The part of `expo-updates` this module uses. */
export interface OtaModule {
  isEnabled: boolean;
  checkForUpdateAsync(): Promise<{ isAvailable: boolean; isRollBackToEmbedded?: boolean }>;
  fetchUpdateAsync(): Promise<{ isNew: boolean; isRollBackToEmbedded?: boolean }>;
  reloadAsync(): Promise<void>;
}

export interface DownloadedApk {
  sha256(): Promise<string>;
  /** Hands the file to the Android package installer. */
  install(): Promise<void>;
  remove(): void;
}

export interface ApkInstaller {
  download(url: string, fileName: string, signal: AbortSignal): Promise<DownloadedApk>;
}

export interface AppUpdateDeps {
  fetchFn?: typeof fetch;
  platform?: string;
  isExpoGo?: boolean;
  currentVersion?: string;
  /** null: `expo-updates` is not in this build. */
  ota?: OtaModule | null;
  /** null: this build cannot download and install an APK. */
  installer?: ApkInstaller | null;
  openUrl?: (url: string) => Promise<unknown>;
}

export function isExpoGo(): boolean {
  return Constants.executionEnvironment === "storeClient";
}

/** The installed app version. In Expo Go the native version belongs to Expo Go itself. */
export function getCurrentAppVersion(expoGo: boolean = isExpoGo()): string {
  const own = expoGo ? Constants.expoConfig?.version : Application.nativeApplicationVersion;
  return own || "0.1.0";
}

function loadOtaModule(): OtaModule | null {
  try {
    // Loaded lazily: a build without the native module must still open Settings.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require("expo-updates") as OtaModule;
  } catch {
    return null;
  }
}

function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timed out")), ms);
    work.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      }
    );
  });
}

async function checkOta(ota: OtaModule | null): Promise<OtaState> {
  try {
    if (!ota || !ota.isEnabled) return "disabled";
    const result = await withTimeout(ota.checkForUpdateAsync(), REQUEST_TIMEOUT_MS);
    return result.isAvailable || result.isRollBackToEmbedded ? "available" : "none";
  } catch {
    return "error";
  }
}

/** GET with a time limit that covers the body as well as the headers. */
async function getText(
  fetchFn: typeof fetch,
  url: string,
  accept: string
): Promise<{ status: number; ok: boolean; url: string; text: string }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetchFn(url, {
      headers: { accept },
      signal: controller.signal,
    });
    const text = response.ok ? await response.text() : "";
    return { status: response.status, ok: response.ok, url: response.url, text };
  } finally {
    clearTimeout(timer);
  }
}

function emptyRelease(release: ReleaseState): ReleaseCheck {
  return {
    release,
    latestVersion: null,
    releaseUrl: RELEASES_PAGE_URL,
    notes: "",
    apk: null,
    checksums: null,
  };
}

function findAsset(assets: unknown, name: string): ReleaseAsset | null {
  if (!Array.isArray(assets)) return null;
  for (const asset of assets) {
    if (
      asset?.name === name &&
      typeof asset.browser_download_url === "string" &&
      isTrustedAssetUrl(asset.browser_download_url)
    ) {
      return { name, url: asset.browser_download_url };
    }
  }
  return null;
}

async function checkRelease(fetchFn: typeof fetch, currentVersion: string): Promise<ReleaseCheck> {
  let reply: Awaited<ReturnType<typeof getText>>;
  try {
    reply = await getText(fetchFn, LATEST_RELEASE_API, "application/vnd.github+json");
  } catch {
    return emptyRelease("offline");
  }
  // 404: no published release, or the repository is not visible without signing in.
  if (reply.status === 404) return emptyRelease("no_release");
  if (reply.status === 403 || reply.status === 429) return emptyRelease("rate_limited");
  if (!reply.ok) return emptyRelease("error");

  let body: any;
  try {
    body = JSON.parse(reply.text);
  } catch {
    return emptyRelease("error");
  }
  const tag = typeof body?.tag_name === "string" ? body.tag_name.trim() : "";
  const order = compareVersions(tag, currentVersion);
  if (order === null) return emptyRelease("error");

  const page = typeof body.html_url === "string" ? body.html_url : "";
  return {
    release: order > 0 ? "update_available" : "up_to_date",
    latestVersion: tag.replace(/^(?:mobile-)?v/i, ""),
    releaseUrl: isTrustedReleasePageUrl(page) ? page : RELEASES_PAGE_URL,
    notes: typeof body.body === "string" ? body.body : "",
    apk: findAsset(body.assets, APK_ASSET_NAME),
    checksums: findAsset(body.assets, CHECKSUMS_ASSET_NAME),
  };
}

/** Checks the newest release and the OTA channel side by side. Never throws. */
export async function checkAppUpdate(deps: AppUpdateDeps = {}): Promise<AppUpdateCheck> {
  const currentVersion =
    deps.currentVersion ?? getCurrentAppVersion(deps.isExpoGo ?? isExpoGo());
  const ota = deps.ota === undefined ? loadOtaModule() : deps.ota;
  const [release, otaState] = await Promise.all([
    checkRelease(deps.fetchFn ?? fetch, currentVersion),
    checkOta(ota),
  ]);
  return { ...release, currentVersion, ota: otaState };
}

// ---------------------------------------------------------------------------------------------
// Phone app: install
// ---------------------------------------------------------------------------------------------

export type BrowserReason =
  | "ios"
  | "other_platform"
  | "expo_go"
  | "no_apk"
  | "unverified"
  | "native_unavailable"
  | "download_failed"
  | "installer_failed";

export type AppInstallOutcome =
  | { kind: "installer_opened" }
  | { kind: "browser_opened"; reason: BrowserReason }
  | { kind: "failed"; reason: "checksum_mismatch" | "open_failed" };

const APK_MIME_TYPE = "application/vnd.android.package-archive";
const FLAG_GRANT_READ_URI_PERMISSION = 1;

function loadApkInstaller(): ApkInstaller | null {
  try {
    // Loaded lazily: without these native modules the browser fallback still works.
    /* eslint-disable @typescript-eslint/no-require-imports */
    const { File, Paths } = require("expo-file-system") as typeof import("expo-file-system");
    const intents = require("expo-intent-launcher") as typeof import("expo-intent-launcher");
    /* eslint-enable @typescript-eslint/no-require-imports */
    return {
      async download(url, fileName, signal) {
        const file = await File.downloadFileAsync(url, new File(Paths.cache, fileName), {
          idempotent: true,
          signal,
        });
        return {
          sha256: () => file.digest("SHA-256"),
          async install() {
            await intents.startActivityAsync("android.intent.action.VIEW", {
              data: file.contentUri,
              type: APK_MIME_TYPE,
              flags: FLAG_GRANT_READ_URI_PERMISSION,
            });
          },
          remove() {
            try {
              file.delete();
            } catch {
              // The cache is cleared by the system anyway.
            }
          },
        };
      },
    };
  } catch {
    return null;
  }
}

async function openInBrowser(
  url: string,
  reason: BrowserReason,
  openUrl: (target: string) => Promise<unknown>
): Promise<AppInstallOutcome> {
  try {
    await openUrl(url);
    return { kind: "browser_opened", reason };
  } catch {
    return { kind: "failed", reason: "open_failed" };
  }
}

/** The published digest of the APK, or null when it cannot be read from a trusted address. */
async function expectedApkDigest(
  fetchFn: typeof fetch,
  checksums: ReleaseAsset
): Promise<{ digest: string | null; reachable: boolean }> {
  try {
    const reply = await getText(fetchFn, checksums.url, "application/octet-stream");
    if (!reply.ok) return { digest: null, reachable: false };
    // `url` is where the redirects ended; some runtimes leave it empty.
    if (reply.url && !isTrustedAssetUrl(reply.url, { redirected: true })) {
      return { digest: null, reachable: true };
    }
    return { digest: parseChecksum(reply.text, APK_ASSET_NAME), reachable: true };
  } catch {
    return { digest: null, reachable: false };
  }
}

/**
 * Installs a newer native release. Android downloads the APK, verifies it against
 * `SHA256SUMS-mobile.txt` and opens the system installer; when that is not possible the browser
 * gets the APK or the release page. A checksum mismatch stops without a fallback. iOS and other
 * platforms only open the release page. Never throws.
 */
export async function installAppUpdate(
  check: AppUpdateCheck,
  deps: AppUpdateDeps = {}
): Promise<AppInstallOutcome> {
  const platform = deps.platform ?? Platform.OS;
  const openUrl = deps.openUrl ?? ((url: string) => Linking.openURL(url));
  const page = isTrustedReleasePageUrl(check.releaseUrl) ? check.releaseUrl : RELEASES_PAGE_URL;

  if (platform !== "android") {
    return openInBrowser(page, platform === "ios" ? "ios" : "other_platform", openUrl);
  }
  const apk = check.apk && isTrustedAssetUrl(check.apk.url) ? check.apk : null;
  if (!apk) return openInBrowser(page, "no_apk", openUrl);
  if (deps.isExpoGo ?? isExpoGo()) return openInBrowser(apk.url, "expo_go", openUrl);

  const installer = deps.installer === undefined ? loadApkInstaller() : deps.installer;
  if (!installer) return openInBrowser(apk.url, "native_unavailable", openUrl);

  const checksums =
    check.checksums && isTrustedAssetUrl(check.checksums.url) ? check.checksums : null;
  // Nothing to verify against: the release page lets the user decide.
  if (!checksums) return openInBrowser(page, "unverified", openUrl);
  const expected = await expectedApkDigest(deps.fetchFn ?? fetch, checksums);
  if (!expected.digest) {
    return expected.reachable
      ? openInBrowser(page, "unverified", openUrl)
      : openInBrowser(apk.url, "download_failed", openUrl);
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), APK_DOWNLOAD_TIMEOUT_MS);
  let downloaded: DownloadedApk;
  try {
    downloaded = await installer.download(apk.url, APK_ASSET_NAME, controller.signal);
  } catch {
    return openInBrowser(apk.url, "download_failed", openUrl);
  } finally {
    clearTimeout(timer);
  }

  let actual: string;
  try {
    actual = (await downloaded.sha256()).toLowerCase();
  } catch {
    downloaded.remove();
    return openInBrowser(page, "unverified", openUrl);
  }
  if (actual !== expected.digest) {
    downloaded.remove();
    return { kind: "failed", reason: "checksum_mismatch" };
  }

  try {
    await downloaded.install();
    return { kind: "installer_opened" };
  } catch {
    return openInBrowser(apk.url, "installer_failed", openUrl);
  }
}

export type OtaOutcome = "reloading" | "nothing_new" | "failed";

/** Downloads the OTA (JavaScript) update and reloads the app. Never throws. */
export async function applyOtaUpdate(deps: AppUpdateDeps = {}): Promise<OtaOutcome> {
  const ota = deps.ota === undefined ? loadOtaModule() : deps.ota;
  try {
    if (!ota || !ota.isEnabled) return "failed";
    const fetched = await ota.fetchUpdateAsync();
    if (!fetched.isNew && !fetched.isRollBackToEmbedded) return "nothing_new";
    await ota.reloadAsync();
    return "reloading";
  } catch {
    return "failed";
  }
}

// ---------------------------------------------------------------------------------------------
// Paired PC
// ---------------------------------------------------------------------------------------------

export type PcInstallMode = "pip_wheel" | "frozen_sidecar" | "editable_git";

const PC_INSTALL_MODES: readonly string[] = ["pip_wheel", "frozen_sidecar", "editable_git"];

/** `update check` data (`vt.update.check.v1`). */
export interface PcUpdateStatus {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  install_mode: PcInstallMode;
  release_url: string | null;
  published_at: string | null;
  notes: string;
}

/** `update install` data (`vt.update.install.v1`). */
export interface PcUpdateResult {
  updated: boolean;
  version: string;
  restart_required: boolean;
  install_mode: PcInstallMode;
  message: string;
}

export interface PcUpdateProgress {
  stage: string;
  percent: number;
  label: string;
}

export const PC_CHECK_ARGV = ["update", "check", "--force"] as const;
export const PC_INSTALL_ARGV = ["update", "install", "--force", "--ndjson"] as const;
/** The PC asks GitHub, with retries, before it answers. */
const PC_CHECK_TIMEOUT_MS = 60000;

function badResponse(): RemoteError {
  return new RemoteError("BAD_RESPONSE", "Unexpected update data from the server");
}

export async function checkPcUpdate(transport: Transport): Promise<PcUpdateStatus> {
  const envelope = await transport.run([...PC_CHECK_ARGV], { timeoutMs: PC_CHECK_TIMEOUT_MS });
  const data = unwrap(envelope) as PcUpdateStatus;
  if (
    typeof data?.current_version !== "string" ||
    typeof data.update_available !== "boolean" ||
    !PC_INSTALL_MODES.includes(data.install_mode)
  ) {
    throw badResponse();
  }
  return data;
}

/**
 * Runs `update install` on the PC. It is streamed because pip takes far longer than the time
 * limit of a plain call; the server cancels the command if the stream is dropped before pip
 * starts, so the screen never cancels it.
 */
export async function installPcUpdate(
  transport: Transport,
  onProgress: (progress: PcUpdateProgress) => void
): Promise<PcUpdateResult> {
  const handle = transport.stream([...PC_INSTALL_ARGV], (event: CliEvent) => {
    if (event.event !== "progress") return;
    onProgress({
      stage: String(event.stage ?? ""),
      percent: typeof event.percent === "number" ? event.percent : 0,
      label: String(event.label ?? ""),
    });
  });
  const data = unwrap(await handle.done) as PcUpdateResult;
  if (typeof data?.updated !== "boolean" || !PC_INSTALL_MODES.includes(data.install_mode)) {
    throw badResponse();
  }
  return data;
}

export type PcUpdateFailure =
  /** The PC server is older than the update command, or does not let a phone run it. */
  | { kind: "unsupported" }
  | { kind: "connection" }
  | { kind: "command"; message: string };

export function describePcUpdateError(error: unknown): PcUpdateFailure {
  if (error instanceof RemoteError) {
    if (error.kind === "FORBIDDEN_COMMAND") return { kind: "unsupported" };
    if (["NETWORK", "TIMEOUT", "ABORTED", "BAD_RESPONSE"].includes(error.kind)) {
      return { kind: "connection" };
    }
    return { kind: "command", message: error.message };
  }
  if (error instanceof CommandError) {
    if (error.code === "USAGE" && error.message.startsWith("unknown command")) {
      return { kind: "unsupported" };
    }
    return { kind: "command", message: error.message };
  }
  return { kind: "command", message: error instanceof Error ? error.message : String(error) };
}

import * as Linking from "expo-linking";
import * as IntentLauncher from "expo-intent-launcher";
import * as Updates from "expo-updates";
import {
  APK_ASSET_NAME,
  CHECKSUMS_ASSET_NAME,
  LATEST_RELEASE_API,
  RELEASES_PAGE_URL,
  applyOtaUpdate,
  checkAppUpdate,
  checkPcUpdate,
  compareVersions,
  describePcUpdateError,
  getCurrentAppVersion,
  installAppUpdate,
  installPcUpdate,
  isTrustedAssetUrl,
  isTrustedReleasePageUrl,
  parseChecksum,
  type AppUpdateCheck,
  type OtaModule,
  type PcInstallMode,
} from "../updateControl";
import type { Transport } from "../../../api/transport";
import { CommandError, RemoteError } from "../../../api/errors";

const mockDownload = jest.fn();
const mockDigest = jest.fn();
const mockDelete = jest.fn();

jest.mock("expo-file-system", () => {
  class MockFile {
    uri: string;
    constructor(...parts: string[]) {
      this.uri = parts.join("/");
    }
    static downloadFileAsync(url: string, destination: MockFile, options: unknown) {
      mockDownload(url, destination.uri, options);
      return Promise.resolve({
        contentUri: "content://vt/apk",
        digest: mockDigest,
        delete: mockDelete,
      });
    }
  }
  return { File: MockFile, Paths: { cache: "file:///cache" } };
});

jest.mock("expo-intent-launcher", () => ({
  startActivityAsync: jest.fn(),
}));

jest.mock("expo-updates", () => ({
  isEnabled: true,
  checkForUpdateAsync: jest.fn(),
  fetchUpdateAsync: jest.fn(),
  reloadAsync: jest.fn(),
}));

jest.mock("expo-linking", () => ({ openURL: jest.fn() }));

jest.mock("expo-application", () => ({ nativeApplicationVersion: "1.4.0" }));

jest.mock("expo-constants", () => ({
  __esModule: true,
  default: { executionEnvironment: "standalone", expoConfig: { version: "0.9.0" } },
}));

const DOWNLOAD = "https://github.com/EquitySI/vth-oss/releases/download/v1.5.0";
const APK_URL = `${DOWNLOAD}/${APK_ASSET_NAME}`;
const SUMS_URL = `${DOWNLOAD}/${CHECKSUMS_ASSET_NAME}`;
const PAGE_URL = "https://github.com/EquitySI/vth-oss/releases/tag/v1.5.0";
const DIGEST = "a".repeat(64);

function reply(
  body: string,
  options: { status?: number; url?: string } = {}
): Response {
  const status = options.status ?? 200;
  return {
    status,
    ok: status >= 200 && status < 300,
    url: options.url ?? "",
    text: () => Promise.resolve(body),
  } as unknown as Response;
}

function releaseBody(overrides: Record<string, unknown> = {}): string {
  return JSON.stringify({
    tag_name: "v1.5.0",
    html_url: PAGE_URL,
    body: "Fixes",
    assets: [
      { name: APK_ASSET_NAME, browser_download_url: APK_URL },
      { name: "SHA256SUMS.txt", browser_download_url: `${DOWNLOAD}/SHA256SUMS.txt` },
      { name: CHECKSUMS_ASSET_NAME, browser_download_url: SUMS_URL },
    ],
    ...overrides,
  });
}

const fetchReturning = (response: Response) =>
  jest.fn().mockResolvedValue(response) as unknown as typeof fetch;

const available: AppUpdateCheck = {
  release: "update_available",
  currentVersion: "1.4.0",
  latestVersion: "1.5.0",
  releaseUrl: PAGE_URL,
  notes: "Fixes",
  apk: { name: APK_ASSET_NAME, url: APK_URL },
  checksums: { name: CHECKSUMS_ASSET_NAME, url: SUMS_URL },
  ota: "disabled",
};

const sumsListing = `${"b".repeat(64)}  vectortrading-ios.ipa\n${DIGEST}  ${APK_ASSET_NAME}\n`;

function fakeInstaller(
  options: { sha?: string; downloadFails?: boolean; shaFails?: boolean; installFails?: boolean } = {}
) {
  const apk = {
    sha256: jest.fn(() =>
      options.shaFails
        ? Promise.reject(new Error("no digest"))
        : Promise.resolve(options.sha ?? DIGEST)
    ),
    install: jest.fn(() =>
      options.installFails ? Promise.reject(new Error("not allowed")) : Promise.resolve()
    ),
    remove: jest.fn(),
  };
  const download = jest.fn((_url: string, _name: string, _signal: AbortSignal) =>
    options.downloadFails ? Promise.reject(new Error("disk full")) : Promise.resolve(apk)
  );
  return { apk, installer: { download } };
}

function fakeOta(overrides: Partial<OtaModule> = {}): OtaModule {
  return {
    isEnabled: true,
    checkForUpdateAsync: jest.fn().mockResolvedValue({ isAvailable: false }),
    fetchUpdateAsync: jest.fn().mockResolvedValue({ isNew: true }),
    reloadAsync: jest.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
});

describe("compareVersions", () => {
  it.each([
    ["1.5.0", "1.4.9", 1],
    ["v1.4.0", "1.4", 0],
    ["1.4.0", "1.10.0", -1],
    ["mobile-v2.0.0", "1.9.9", 1],
    ["1.5.0-rc.1", "1.5.0", -1],
    ["1.5.0", "1.5.0rc1", 1],
    ["1.5.0-rc.2", "1.5.0-rc.10", -1],
    ["1.5.0.dev1", "1.5.0a1", -1],
    ["1.5.0-beta", "1.5.0-alpha", 1],
    ["1.5.0+build.7", "1.5.0", 0],
  ])("compares %s with %s", (left, right, expected) => {
    expect(compareVersions(left, right)).toBe(expected);
  });

  it("returns null for text that is not a version", () => {
    expect(compareVersions("nightly", "1.0.0")).toBeNull();
    expect(compareVersions("1.0.0", "")).toBeNull();
  });
});

describe("trusted addresses", () => {
  it("asks the public core's releases", () => {
    expect(LATEST_RELEASE_API).toBe("https://api.github.com/repos/EquitySI/vth-oss/releases/latest");
    expect(RELEASES_PAGE_URL).toBe("https://github.com/EquitySI/vth-oss/releases/latest");
  });

  it("accepts release assets of this repository", () => {
    expect(isTrustedAssetUrl(APK_URL)).toBe(true);
  });

  it.each([
    APK_URL.replace("https:", "http:"),
    "https://github.com/someone/vth-oss/releases/download/v1/x.apk",
    "https://github.com.evil.example/EquitySI/vth-oss/releases/download/v1/x.apk",
    "https://evil.example/EquitySI/vth-oss/releases/download/v1/x.apk",
    "https://github.com@evil.example/EquitySI/vth-oss/releases/download/v1/x.apk",
    "https://user@github.com/EquitySI/vth-oss/releases/download/v1/x.apk",
    "https://github.com:8443/EquitySI/vth-oss/releases/download/v1/x.apk",
    `${DOWNLOAD}/../../../../other/repo/x.apk`,
    `${DOWNLOAD}/%2e%2e/%2E%2E/x.apk`,
    `${DOWNLOAD}/..%2fx.apk`,
    `${DOWNLOAD}\\x.apk`,
    `${DOWNLOAD}/%zz.apk`,
    ` ${APK_URL}`,
    "https://github.com/EquitySI/vth-oss/archive/main.zip",
    "intent://github.com/EquitySI/vth-oss/releases/download/v1/x.apk",
    "",
  ])("rejects %p", (url) => {
    expect(isTrustedAssetUrl(url)).toBe(false);
    expect(isTrustedAssetUrl(url, { redirected: true })).toBe(false);
  });

  it.each(["objects.githubusercontent.com", "release-assets.githubusercontent.com"])(
    "accepts %s only as a redirect target",
    (host) => {
      const url = `https://${host}/asset/123?sig=abc%2F`;
      expect(isTrustedAssetUrl(url)).toBe(false);
      expect(isTrustedAssetUrl(url, { redirected: true })).toBe(true);
    }
  );

  it("accepts only release pages of this repository", () => {
    expect(isTrustedReleasePageUrl(PAGE_URL)).toBe(true);
    expect(isTrustedReleasePageUrl(RELEASES_PAGE_URL)).toBe(true);
    expect(isTrustedReleasePageUrl("https://github.com/other/repo/releases/tag/v1")).toBe(false);
    expect(isTrustedReleasePageUrl("https://evil.example/releases")).toBe(false);
  });
});

describe("parseChecksum", () => {
  it("reads plain, binary-marked and ./ entries with CRLF endings", () => {
    const upper = DIGEST.toUpperCase();
    for (const prefix of ["  ", " *", "  ./"]) {
      expect(parseChecksum(`${upper}${prefix}${APK_ASSET_NAME}\r\n`, APK_ASSET_NAME)).toBe(DIGEST);
    }
  });

  it("returns null without an exact, well-formed entry", () => {
    expect(parseChecksum(`${DIGEST}  other-${APK_ASSET_NAME}\n`, APK_ASSET_NAME)).toBeNull();
    expect(parseChecksum(`abc123  ${APK_ASSET_NAME}\n`, APK_ASSET_NAME)).toBeNull();
    expect(parseChecksum("<html>Not Found</html>", APK_ASSET_NAME)).toBeNull();
  });
});

describe("getCurrentAppVersion", () => {
  it("uses the native version in a build and the app config in Expo Go", () => {
    expect(getCurrentAppVersion()).toBe("1.4.0");
    expect(getCurrentAppVersion(true)).toBe("0.9.0");
  });
});

describe("checkAppUpdate", () => {
  const base = { currentVersion: "1.4.0", ota: null };

  it("asks the latest release and uses the mobile checksum asset", async () => {
    const fetchFn = fetchReturning(reply(releaseBody()));
    const check = await checkAppUpdate({ ...base, fetchFn });

    expect((fetchFn as unknown as jest.Mock).mock.calls[0][0]).toBe(LATEST_RELEASE_API);
    expect(CHECKSUMS_ASSET_NAME).toBe("SHA256SUMS-mobile.txt");
    expect(APK_ASSET_NAME).toBe("vectortrading-android-apk.apk");
    expect(check).toEqual(available);
  });

  it("reports up to date for the installed and for an older release", async () => {
    for (const tag of ["v1.4.0", "v1.3.9"]) {
      const check = await checkAppUpdate({
        ...base,
        fetchFn: fetchReturning(reply(releaseBody({ tag_name: tag }))),
      });
      expect(check.release).toBe("up_to_date");
    }
  });

  it.each([
    [404, "no_release"],
    [403, "rate_limited"],
    [429, "rate_limited"],
    [500, "error"],
  ])("maps HTTP %i to %s", async (status, release) => {
    const check = await checkAppUpdate({
      ...base,
      fetchFn: fetchReturning(reply("{}", { status })),
    });
    expect(check).toMatchObject({ release, latestVersion: null, releaseUrl: RELEASES_PAGE_URL });
  });

  it("degrades to offline when the request fails", async () => {
    const fetchFn = jest.fn().mockRejectedValue(new TypeError("Network request failed"));
    const check = await checkAppUpdate({ ...base, fetchFn: fetchFn as unknown as typeof fetch });
    expect(check.release).toBe("offline");
  });

  it("gives up on a request that never answers", async () => {
    jest.useFakeTimers();
    try {
      const fetchFn = jest.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener("abort", () => reject(new Error("aborted")));
          })
      );
      const pending = checkAppUpdate({
        ...base,
        ota: fakeOta({ checkForUpdateAsync: () => new Promise(() => {}) }),
        fetchFn: fetchFn as unknown as typeof fetch,
      });
      await jest.advanceTimersByTimeAsync(15000);
      await expect(pending).resolves.toMatchObject({ release: "offline", ota: "error" });
    } finally {
      jest.useRealTimers();
    }
  });

  it.each(["<html></html>", "null", '{"tag_name":"nightly"}', "{}"])(
    "reports an error for the reply %p",
    async (body) => {
      const check = await checkAppUpdate({ ...base, fetchFn: fetchReturning(reply(body)) });
      expect(check.release).toBe("error");
    }
  );

  it("drops untrusted assets and replaces an untrusted release page", async () => {
    const body = releaseBody({
      html_url: "https://evil.example/release",
      assets: [
        { name: APK_ASSET_NAME, browser_download_url: "https://evil.example/a.apk" },
        {
          name: CHECKSUMS_ASSET_NAME,
          browser_download_url: "https://objects.githubusercontent.com/sums",
        },
      ],
    });
    const check = await checkAppUpdate({ ...base, fetchFn: fetchReturning(reply(body)) });
    expect(check).toMatchObject({ apk: null, checksums: null, releaseUrl: RELEASES_PAGE_URL });
  });

  it("does not take the desktop checksum file for the mobile one", async () => {
    const body = releaseBody({
      assets: [{ name: "SHA256SUMS.txt", browser_download_url: `${DOWNLOAD}/SHA256SUMS.txt` }],
    });
    const check = await checkAppUpdate({ ...base, fetchFn: fetchReturning(reply(body)) });
    expect(check.checksums).toBeNull();
  });

  it.each<[string, OtaModule | null, string]>([
    ["no module", null, "disabled"],
    ["a disabled module", fakeOta({ isEnabled: false }), "disabled"],
    ["no OTA update", fakeOta(), "none"],
    [
      "an OTA update",
      fakeOta({ checkForUpdateAsync: () => Promise.resolve({ isAvailable: true }) }),
      "available",
    ],
    [
      "a rollback",
      fakeOta({
        checkForUpdateAsync: () =>
          Promise.resolve({ isAvailable: false, isRollBackToEmbedded: true }),
      }),
      "available",
    ],
    [
      "a failing OTA check",
      fakeOta({ checkForUpdateAsync: () => Promise.reject(new Error("dev client")) }),
      "error",
    ],
  ])("reports OTA with %s", async (_name, ota, expected) => {
    const check = await checkAppUpdate({
      currentVersion: "1.4.0",
      ota,
      fetchFn: fetchReturning(reply("{}", { status: 404 })),
    });
    expect(check.ota).toBe(expected);
  });

  it("loads expo-updates and the installed version by default", async () => {
    (Updates.checkForUpdateAsync as jest.Mock).mockResolvedValue({ isAvailable: true });
    const check = await checkAppUpdate({ fetchFn: fetchReturning(reply(releaseBody())) });
    expect(check).toMatchObject({ currentVersion: "1.4.0", ota: "available" });
  });
});

describe("installAppUpdate", () => {
  const openUrl = jest.fn();
  beforeEach(() => openUrl.mockResolvedValue(true));

  const android = (extra: Parameters<typeof installAppUpdate>[1] = {}) => ({
    platform: "android",
    isExpoGo: false,
    openUrl,
    fetchFn: fetchReturning(reply(sumsListing)),
    ...extra,
  });

  it("opens only the release page on iOS", async () => {
    const { installer } = fakeInstaller();
    const outcome = await installAppUpdate(available, { platform: "ios", openUrl, installer });
    expect(outcome).toEqual({ kind: "browser_opened", reason: "ios" });
    expect(openUrl).toHaveBeenCalledWith(PAGE_URL);
    expect(installer.download).not.toHaveBeenCalled();
  });

  it("opens the release page on another platform", async () => {
    const outcome = await installAppUpdate(available, { platform: "web", openUrl });
    expect(outcome).toEqual({ kind: "browser_opened", reason: "other_platform" });
  });

  it("downloads, verifies and hands the APK to the installer on Android", async () => {
    const { apk, installer } = fakeInstaller({ sha: DIGEST.toUpperCase() });
    const deps = android({ installer });
    const outcome = await installAppUpdate(available, deps);

    expect(outcome).toEqual({ kind: "installer_opened" });
    expect((deps.fetchFn as unknown as jest.Mock).mock.calls[0][0]).toBe(SUMS_URL);
    expect(installer.download.mock.calls[0].slice(0, 2)).toEqual([APK_URL, APK_ASSET_NAME]);
    expect(apk.install).toHaveBeenCalledTimes(1);
    expect(openUrl).not.toHaveBeenCalled();
  });

  it("accepts checksums that GitHub redirected to its asset host", async () => {
    const outcome = await installAppUpdate(
      available,
      android({
        installer: fakeInstaller().installer,
        fetchFn: fetchReturning(
          reply(sumsListing, { url: "https://release-assets.githubusercontent.com/x?sig=1" })
        ),
      })
    );
    expect(outcome).toEqual({ kind: "installer_opened" });
  });

  it("deletes a mismatching APK and offers no fallback", async () => {
    const { apk, installer } = fakeInstaller({ sha: "c".repeat(64) });
    const outcome = await installAppUpdate(available, android({ installer }));

    expect(outcome).toEqual({ kind: "failed", reason: "checksum_mismatch" });
    expect(apk.remove).toHaveBeenCalled();
    expect(apk.install).not.toHaveBeenCalled();
    expect(openUrl).not.toHaveBeenCalled();
  });

  it.each<[string, Partial<AppUpdateCheck>, Response]>([
    ["there is no checksum asset", { checksums: null }, reply(sumsListing)],
    [
      "the checksum asset is untrusted",
      { checksums: { name: CHECKSUMS_ASSET_NAME, url: "https://evil.example/sums" } },
      reply(sumsListing),
    ],
    ["the listing has no APK entry", {}, reply(`${DIGEST}  other.apk\n`)],
    [
      "the checksums were redirected elsewhere",
      {},
      reply(sumsListing, { url: "https://evil.example/sums" }),
    ],
  ])("opens the release page unverified when %s", async (_name, change, response) => {
    const { installer } = fakeInstaller();
    const outcome = await installAppUpdate(
      { ...available, ...change },
      android({ installer, fetchFn: fetchReturning(response) })
    );
    expect(outcome).toEqual({ kind: "browser_opened", reason: "unverified" });
    expect(openUrl).toHaveBeenCalledWith(PAGE_URL);
    expect(installer.download).not.toHaveBeenCalled();
  });

  it("opens the release page and removes a file it cannot hash", async () => {
    const { apk, installer } = fakeInstaller({ shaFails: true });
    const outcome = await installAppUpdate(available, android({ installer }));
    expect(outcome).toEqual({ kind: "browser_opened", reason: "unverified" });
    expect(apk.remove).toHaveBeenCalled();
    expect(apk.install).not.toHaveBeenCalled();
  });

  it.each<[string, Parameters<typeof installAppUpdate>[1], string]>([
    ["in Expo Go", { isExpoGo: true }, "expo_go"],
    ["without native modules", { installer: null }, "native_unavailable"],
    [
      "when the checksums cannot be fetched",
      { fetchFn: fetchReturning(reply("", { status: 503 })) },
      "download_failed",
    ],
    [
      "when the download fails",
      { installer: fakeInstaller({ downloadFails: true }).installer },
      "download_failed",
    ],
    [
      "when the installer is refused",
      { installer: fakeInstaller({ installFails: true }).installer },
      "installer_failed",
    ],
  ])("falls back to the APK link %s", async (_name, change, reason) => {
    const outcome = await installAppUpdate(
      available,
      android({ installer: fakeInstaller().installer, ...change })
    );
    expect(outcome).toEqual({ kind: "browser_opened", reason });
    expect(openUrl).toHaveBeenCalledWith(APK_URL);
  });

  it.each<[string, AppUpdateCheck["apk"]]>([
    ["missing", null],
    ["untrusted", { name: APK_ASSET_NAME, url: "https://evil.example/a.apk" }],
  ])("opens the release page when the APK is %s", async (_name, apk) => {
    const outcome = await installAppUpdate({ ...available, apk }, android());
    expect(outcome).toEqual({ kind: "browser_opened", reason: "no_apk" });
    expect(openUrl).toHaveBeenCalledWith(PAGE_URL);
  });

  it("never opens an untrusted release page", async () => {
    await installAppUpdate(
      { ...available, releaseUrl: "https://evil.example/page" },
      { platform: "ios", openUrl }
    );
    expect(openUrl).toHaveBeenCalledWith(RELEASES_PAGE_URL);
  });

  it("reports a browser that cannot be opened", async () => {
    openUrl.mockRejectedValue(new Error("no browser"));
    const outcome = await installAppUpdate(available, { platform: "ios", openUrl });
    expect(outcome).toEqual({ kind: "failed", reason: "open_failed" });
  });

  it("uses expo-file-system, expo-intent-launcher and expo-linking by default", async () => {
    mockDigest.mockResolvedValue(DIGEST);
    (IntentLauncher.startActivityAsync as jest.Mock).mockResolvedValue({ resultCode: 0 });

    const outcome = await installAppUpdate(available, {
      platform: "android",
      isExpoGo: false,
      fetchFn: fetchReturning(reply(sumsListing)),
    });

    expect(outcome).toEqual({ kind: "installer_opened" });
    expect(mockDownload).toHaveBeenCalledWith(
      APK_URL,
      `file:///cache/${APK_ASSET_NAME}`,
      expect.objectContaining({ idempotent: true })
    );
    expect(mockDigest).toHaveBeenCalledWith("SHA-256");
    expect(IntentLauncher.startActivityAsync).toHaveBeenCalledWith("android.intent.action.VIEW", {
      data: "content://vt/apk",
      type: "application/vnd.android.package-archive",
      flags: 1,
    });
    expect(Linking.openURL).not.toHaveBeenCalled();
  });
});

describe("applyOtaUpdate", () => {
  it("fetches the update and reloads the app", async () => {
    const ota = fakeOta();
    await expect(applyOtaUpdate({ ota })).resolves.toBe("reloading");
    expect(ota.reloadAsync).toHaveBeenCalled();
  });

  it("does not reload when nothing new was fetched", async () => {
    const ota = fakeOta({ fetchUpdateAsync: () => Promise.resolve({ isNew: false }) });
    await expect(applyOtaUpdate({ ota })).resolves.toBe("nothing_new");
    expect(ota.reloadAsync).not.toHaveBeenCalled();
  });

  it("fails without a usable module or when the download fails", async () => {
    await expect(applyOtaUpdate({ ota: null })).resolves.toBe("failed");
    await expect(applyOtaUpdate({ ota: fakeOta({ isEnabled: false }) })).resolves.toBe("failed");
    const broken = fakeOta({ fetchUpdateAsync: () => Promise.reject(new Error("offline")) });
    await expect(applyOtaUpdate({ ota: broken })).resolves.toBe("failed");
  });
});

describe("paired PC update", () => {
  const status = {
    current_version: "0.1.0",
    latest_version: "0.2.0",
    update_available: true,
    install_mode: "pip_wheel",
    release_url: PAGE_URL,
    published_at: "2026-11-20T00:00:00Z",
    notes: "Server fixes",
  };

  function transportWith(parts: Partial<Transport>): Transport {
    return { run: jest.fn(), stream: jest.fn(), ...parts };
  }

  it("forces a fresh check with a longer time limit", async () => {
    const run = jest.fn().mockResolvedValue({ ok: true, schema: "vt.update.check.v1", data: status });
    await expect(checkPcUpdate(transportWith({ run }))).resolves.toEqual(status);
    expect(run).toHaveBeenCalledWith(["update", "check", "--force"], { timeoutMs: 60000 });
  });

  it("rejects a failed command and data of the wrong shape", async () => {
    const failed = jest.fn().mockResolvedValue({
      ok: false,
      schema: "vt.error.v1",
      error: { code: "DATA", message: "GitHub cannot be reached" },
    });
    await expect(checkPcUpdate(transportWith({ run: failed }))).rejects.toThrow(
      "GitHub cannot be reached"
    );
    const odd = jest.fn().mockResolvedValue({
      ok: true,
      schema: "vt.update.check.v1",
      data: { ...status, install_mode: "snap" },
    });
    await expect(checkPcUpdate(transportWith({ run: odd }))).rejects.toMatchObject({
      kind: "BAD_RESPONSE",
    });
  });

  it.each<[PcInstallMode, boolean]>([
    ["pip_wheel", true],
    ["frozen_sidecar", false],
    ["editable_git", false],
  ])("streams the install for %s and returns its result", async (mode, updated) => {
    const data = {
      updated,
      version: updated ? "0.2.0" : "0.1.0",
      restart_required: updated,
      install_mode: mode,
      message: "done",
    };
    const stream = jest.fn((_argv: string[], onEvent: Parameters<Transport["stream"]>[1]) => {
      onEvent({ event: "start", call_id: "c_1" });
      onEvent({ event: "progress", stage: "downloading", percent: 40.5, label: "wheel" });
      return {
        callId: Promise.resolve("c_1"),
        cancel: jest.fn(),
        done: Promise.resolve({ ok: true, schema: "vt.update.install.v1", data }),
      };
    });
    const progress = jest.fn();

    await expect(installPcUpdate(transportWith({ stream }), progress)).resolves.toEqual(data);
    expect(stream.mock.calls[0][0]).toEqual(["update", "install", "--force", "--ndjson"]);
    expect(progress.mock.calls).toEqual([
      [{ stage: "downloading", percent: 40.5, label: "wheel" }],
    ]);
  });

  it("rejects a failed install", async () => {
    const stream = jest.fn(() => ({
      callId: Promise.resolve(null),
      cancel: jest.fn(),
      done: Promise.resolve({
        ok: false,
        schema: "vt.error.v1",
        error: { code: "DATA", message: "checksum mismatch" },
      }),
    }));
    await expect(installPcUpdate(transportWith({ stream }), jest.fn())).rejects.toThrow(
      "checksum mismatch"
    );
  });

  it.each<[string, unknown, object]>([
    [
      "a command the phone may not run",
      new RemoteError("FORBIDDEN_COMMAND", "Forbidden command", 403),
      { kind: "unsupported" },
    ],
    [
      "a server without the command",
      new CommandError("USAGE", "unknown command: update check"),
      { kind: "unsupported" },
    ],
    ["a lost connection", new RemoteError("NETWORK", "failed"), { kind: "connection" }],
    ["a timeout", new RemoteError("TIMEOUT", "slow"), { kind: "connection" }],
    ["a cut stream", new RemoteError("BAD_RESPONSE", "closed"), { kind: "connection" }],
    [
      "too many calls",
      new RemoteError("TOO_MANY_CALLS", "busy"),
      { kind: "command", message: "busy" },
    ],
    [
      "a command failure",
      new CommandError("CONFIG", "an update is already running"),
      { kind: "command", message: "an update is already running" },
    ],
    ["an unexpected value", "boom", { kind: "command", message: "boom" }],
  ])("describes %s", (_name, error, expected) => {
    expect(describePcUpdateError(error)).toEqual(expected);
  });
});

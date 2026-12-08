// TLS end-to-end check for the app link and the served certificate (Spec 30 §5.9, §8.4).
//
// Started by `scripts/mobile_e2e.py` with `node --import ./e2e/register.mjs ./e2e/tls.ts`.
// This is the Node runner, not a phone: node:https checks that the peer certificate's SHA-256
// equals the `fp` of the app link before the app's own pairing, `me` and `runs list` code is
// allowed to talk to the server. Managed Expo cannot pin a certificate, so a phone check of this
// property is not possible here and this script does not claim one.
import { createHash, X509Certificate } from "node:crypto";
import { readFileSync } from "node:fs";
import { request as httpsRequest, type RequestOptions } from "node:https";
import type { PeerCertificate } from "node:tls";

import { argv } from "../src/api/argv";
import { RemoteError, unwrap } from "../src/api/errors";
import { createHttpTransport } from "../src/api/http";
import { type PairingOptions, type Target } from "../src/api/pairing";
import { normalizeFingerprint } from "../src/api/tls";
import type { Envelope, Transport } from "../src/api/transport";
import type { RunsPage } from "../src/api/types";
import { parseAddress, parsePairLink } from "../src/features/pair/link";
import {
  checkAudit,
  delay,
  milestone,
  pairDevice,
  requiredEnv,
  readSignal,
  whoAmI,
} from "./client";

interface PinnedFetch {
  fetch: typeof fetch;
  peerFingerprints: string[];
}

function check(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(message);
  }
}

function argValue(name: string): string {
  const index = process.argv.indexOf(name);
  if (index < 0 || index + 1 >= process.argv.length) {
    throw new Error(`missing ${name}`);
  }
  return process.argv[index + 1];
}

function checkServerName(host: string, certificate: PeerCertificate): Error | undefined {
  const names = (certificate.subjectaltname ?? "")
    .split(",")
    .map((entry) => entry.trim());
  const expected = `IP Address:${host}`;
  const dns = `DNS:${host}`;
  if (!names.includes(expected) && !names.includes(dns)) {
    return new Error(`the certificate does not cover ${host}`);
  }
  return undefined;
}

/**
 * A `fetch` for the E2E runner whose TLS layer requires the peer certificate fingerprint.
 * `https` also validates the chain against `ca` and the host name against the certificate SAN.
 */
function createPinnedFetch(pin: string, ca: string, expectedHost: string): PinnedFetch {
  const peerFingerprints: string[] = [];

  const fetchFn = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = input instanceof URL ? input : new URL(typeof input === "string" ? input : input.url);
    if (url.protocol !== "https:") {
      throw new Error(`the pinned fetch only talks HTTPS, got ${url.protocol}`);
    }
    const headers = new Headers(init?.headers);
    const options: RequestOptions = {
      method: init?.method ?? "GET",
      headers: Object.fromEntries(headers.entries()),
      ca,
      rejectUnauthorized: true,
      checkServerIdentity: (_servername, certificate) => {
        const actual = createHash("sha256").update(certificate.raw).digest("hex");
        peerFingerprints.push(actual);
        if (actual !== pin) {
          return new Error("certificate fingerprint mismatch");
        }
        return checkServerName(expectedHost, certificate);
      },
    };

    const body = init?.body;
    const payload = body == null ? null : typeof body === "string" ? Buffer.from(body) : null;
    if (body != null && payload === null) {
      throw new Error("the pinned fetch only sends string bodies");
    }
    const signal = init?.signal;
    if (signal?.aborted) {
      throw new DOMException("The operation was aborted.", "AbortError");
    }

    return new Promise<Response>((resolve, reject) => {
      const request = httpsRequest(url, options, (response) => {
        const chunks: Buffer[] = [];
        response.on("data", (chunk: Buffer) => chunks.push(chunk));
        response.on("end", () => {
          const status = response.statusCode ?? 0;
          const responseHeaders = new Headers();
          for (const [key, value] of Object.entries(response.headers)) {
            if (value === undefined) {
              continue;
            }
            responseHeaders.set(key, Array.isArray(value) ? value.join(", ") : value);
          }
          const hasBody = status !== 204 && status !== 304;
          resolve(
            new Response(hasBody ? Buffer.concat(chunks) : null, {
              status,
              headers: responseHeaders,
            })
          );
        });
      });
      request.on("error", reject);
      if (signal) {
        const abort = () =>
          request.destroy(new DOMException("The operation was aborted.", "AbortError"));
        signal.addEventListener("abort", abort, { once: true });
        request.on("close", () => signal.removeEventListener("abort", abort));
      }
      if (payload !== null) {
        request.write(payload);
      }
      request.end();
    });
  };

  return { fetch: fetchFn as typeof fetch, peerFingerprints };
}

async function main(): Promise<void> {
  const home = argValue("--home");
  const host = argValue("--host");
  const port = Number.parseInt(argValue("--port"), 10);
  const link = requiredEnv("VT_E2E_TLS_LINK");
  const appLink = requiredEnv("VT_E2E_TLS_APP_LINK");
  const code = requiredEnv("VT_E2E_TLS_CODE");
  const certPath = requiredEnv("VT_E2E_TLS_CERT");
  const expectedFingerprint = requiredEnv("VT_E2E_TLS_FP");
  const serverName = requiredEnv("VT_E2E_SERVER_NAME");
  const deviceName = requiredEnv("VT_E2E_DEVICE_NAME");
  const platform = requiredEnv("VT_E2E_PLATFORM") === "ios" ? "ios" : "android";

  const pin = normalizeFingerprint(expectedFingerprint);
  check(pin !== null, "the expected fingerprint is not 64 hex characters");
  check(pin === expectedFingerprint, "the expected fingerprint is not canonical lower-case hex");

  const certPem = readFileSync(certPath, "utf8");
  const certificate = new X509Certificate(certPem);
  const diskFingerprint = createHash("sha256").update(certificate.raw).digest("hex");
  check(diskFingerprint === pin, "the certificate on disk does not match the fingerprint");

  if (process.env.VT_E2E_WITH_LINK === "1") {
    const typed = parseAddress(link);
    check(!typed.ok && typed.kind === "HTTPS_NO_FP", "a typed HTTPS address was not refused");
    const parsed = parsePairLink(appLink);
    check(parsed !== null, "the app link parser refused the TLS app link");
    check(parsed.fp === pin, "the TLS app link does not carry the certificate fingerprint");
    check(normalizeFingerprint(parsed.fp) === pin, "the TLS link fingerprint does not normalize");
    check(parsed.host === host, "the TLS app link has another host");
    check(parsed.port === port, "the TLS app link has another port");
    check(parsed.name === serverName, "the TLS app link has another server name");
    milestone("tls_link", { host: parsed.host, port: parsed.port, fp: pin });
  }

  const address = parseAddress(appLink);
  check(address.ok && address.target.fp === pin, "the app refused the TLS app link");
  const target: Target = { scheme: "https", host, port, fp: pin };
  const baseUrl = `https://${host}:${port}`;

  // A pin that does not match the peer certificate must be refused before any response is read.
  const mismatch = createPinnedFetch("0".repeat(64), certPem, host);
  let mismatchMessage = "";
  try {
    await mismatch.fetch(`${baseUrl}/healthz`);
  } catch (error) {
    mismatchMessage = error instanceof Error ? error.message : String(error);
  }
  check(
    mismatchMessage.includes("fingerprint mismatch"),
    "a wrong pin was not refused by the Node runner"
  );
  check(mismatch.peerFingerprints.length > 0, "the wrong-pin handshake presented no certificate");
  check(
    mismatch.peerFingerprints.every((value) => value === pin),
    "the wrong-pin handshake refused another certificate than the served one"
  );
  milestone("tls_pin_mismatch", { refused: true });

  const pinned = createPinnedFetch(pin, certPem, host);
  const fetchFn = pinned.fetch;
  const pairOptions: PairingOptions = { fetchFn };

  if (process.env.VT_E2E_WITH_LINK === "1") {
    const page = await fetchFn(link, { redirect: "error" });
    check(page.status === 200, `the TLS pair page answered ${page.status}`);
    const html = await page.text();
    check(
      html.includes(`href="${appLink.replace(/&/g, "&amp;")}"`),
      "the TLS pair page does not open the app link"
    );
    check(!html.includes(code), "the TLS pair page holds the code");
  }

  const { pairing, response } = await pairDevice(
    target,
    code.replace("-", ""),
    deviceName,
    platform,
    pairOptions
  );
  check(pairing.scheme === "https", "the TLS pairing did not keep the HTTPS scheme");
  check(pairing.fp === pin, "the TLS pairing did not keep the fingerprint");
  milestone("tls_paired", { device_id: response.device_id, scheme: pairing.scheme });

  const meResponse = await whoAmI(pairing, pairOptions);
  check(meResponse.device_id === pairing.deviceId, "me returned another device");
  check(meResponse.scope === "mobile", "me returned another scope");
  milestone("tls_me", { device_id: meResponse.device_id, platform: meResponse.platform });

  const transport: Transport = createHttpTransport({
    baseUrl,
    getToken: () => pairing.token,
    fetchFn,
  });
  const envelope = (await transport.run(argv.runsList({ pageSize: 5 }))) as Envelope<RunsPage>;
  const page = unwrap(envelope);
  check(page.total >= 1, "runs list over HTTPS is empty");
  check(page.items.length >= 1, "runs list over HTTPS returned no items");
  milestone("tls_runs", { total: page.total, items: page.items.length });

  check(pinned.peerFingerprints.length > 0, "the pinned requests presented no certificate");
  check(
    pinned.peerFingerprints.every((value) => value === pin),
    "a pinned request saw another certificate"
  );
  milestone("tls_certificate", {
    fingerprint: pin,
    peer_requests: pinned.peerFingerprints.length,
  });

  const auditBefore = checkAudit(home, pairing.token, code, []);
  check(auditBefore.tokenAbsent, "the audit log holds the token");
  check(auditBefore.codeAbsent, "the audit log holds the pairing code");
  check(auditBefore.bearerAbsent, "the audit log holds an authorization header");
  check(auditBefore.storeTokenAbsent, "the remote store holds the token");
  milestone("tls_audit", {
    lines: auditBefore.lines,
    token_absent: auditBefore.tokenAbsent,
    code_absent: auditBefore.codeAbsent,
    bearer_absent: auditBefore.bearerAbsent,
    store_token_absent: auditBefore.storeTokenAbsent,
  });

  milestone("ready", { device_id: pairing.deviceId });
  const signal = await readSignal();
  check(signal === "revoked", `unexpected revoke signal: ${signal}`);

  let unauthorized: RemoteError | null = null;
  try {
    await whoAmI(pairing, pairOptions);
  } catch (error) {
    if (error instanceof RemoteError) {
      unauthorized = error;
    } else {
      throw error;
    }
  }
  check(unauthorized !== null, "a revoked TLS token was still accepted");
  check(unauthorized.kind === "UNAUTHORIZED", "a revoked TLS token returned another error");
  check(unauthorized.status === 401, "a revoked TLS token returned another status");

  await delay(250);
  const auditAfter = checkAudit(home, pairing.token, code, []);
  check(auditAfter.tokenAbsent, "the audit log holds the token after revoke");
  check(auditAfter.codeAbsent, "the audit log holds the pairing code after revoke");
  check(auditAfter.bearerAbsent, "the audit log holds an authorization header after revoke");
  check(auditAfter.storeTokenAbsent, "the remote store holds the token after revoke");
  check(auditAfter.lines > auditBefore.lines, "the 401 TLS request was not audited");
  milestone("revoked", { status: unauthorized.status, kind: unauthorized.kind });

  milestone("ok", { device_id: pairing.deviceId });
}

void main().then(
  () => {
    process.stdin.pause();
    process.stdin.destroy();
  },
  (error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    milestone("failed", { error: message });
    process.exitCode = 1;
    process.stdin.pause();
    process.stdin.destroy();
  }
);

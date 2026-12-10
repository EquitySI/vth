import {
  FINGERPRINT_HEX_LENGTH,
  base64ToBytes,
  createPinnedFetch,
  fingerprintsMatch,
  formatFingerprint,
  getPinnedHttpNative,
  hasPinnedFingerprint,
  isPinningAvailable,
  normalizeFingerprint,
  type PinnedHttpHead,
  type PinnedHttpNative,
  type PinnedHttpRequest,
} from "../tls";
import { CERTIFICATE_MESSAGE, RemoteError } from "../errors";
import { parseNdjsonStream } from "../ndjson";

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

const b64 = (text: string) => Buffer.from(text, "utf8").toString("base64");

/** A stand-in for the native module: the "server" presents `serverFp` and answers with `chunks`. */
function fakeNative(options: {
  serverFp: string;
  head?: Partial<PinnedHttpHead>;
  chunks?: string[];
  hold?: Promise<void>;
}) {
  const requests: PinnedHttpRequest[] = [];
  const pending = [...(options.chunks ?? [])];
  const native: jest.Mocked<PinnedHttpNative> = {
    request: jest.fn(async (request: PinnedHttpRequest) => {
      requests.push(request);
      if (request.fingerprint !== options.serverFp) {
        // The handshake is refused: nothing was sent, so there is no head and no body.
        throw Object.assign(new Error("no match"), { code: "ERR_CERTIFICATE_MISMATCH" });
      }
      return { status: 200, statusText: "OK", headers: { "content-type": "application/json" }, ...options.head };
    }),
    readChunk: jest.fn(async (_id: string) => {
      await options.hold;
      const next = pending.shift();
      return next === undefined ? null : b64(next);
    }),
    cancel: jest.fn(async (_id: string) => undefined),
  };
  return { native, requests };
}

describe("pinned fetch through the native module (Spec 30 Section 5.9.4)", () => {
  const OTHER = "fedcba9876543210".repeat(4);

  it("sends method, headers, JSON body and the pin, and reads a JSON answer", async () => {
    const { native, requests } = fakeNative({ serverFp: FP, chunks: ['{"ok":', "true}"] });
    const pinnedFetch = createPinnedFetch(native, FP.toUpperCase());

    const response = await pinnedFetch("https://10.0.0.5:8765/api/v1/cli", {
      method: "post",
      headers: { "Content-Type": "application/json", Authorization: "Bearer t" },
      body: JSON.stringify({ argv: ["version"] }),
      redirect: "error",
    });

    expect(requests).toHaveLength(1);
    expect(requests[0]).toMatchObject({
      url: "https://10.0.0.5:8765/api/v1/cli",
      method: "POST",
      headers: { "content-type": "application/json", authorization: "Bearer t" },
      body: '{"argv":["version"]}',
      fingerprint: FP,
    });
    expect(response.ok).toBe(true);
    expect(response.status).toBe(200);
    expect(response.headers.get("Content-Type")).toBe("application/json");
    await expect(response.json()).resolves.toEqual({ ok: true });
  });

  it("fails with CERTIFICATE and its text when the certificate is another one, reading no body", async () => {
    const { native } = fakeNative({ serverFp: OTHER, chunks: ["secret"] });
    const pinnedFetch = createPinnedFetch(native, FP);

    const failure = await pinnedFetch("https://10.0.0.5:8765/api/v1/cli", {
      method: "POST",
      headers: { authorization: "Bearer t" },
      body: "{}",
    }).catch((err: unknown) => err);

    expect(failure).toBeInstanceOf(RemoteError);
    expect(failure).toMatchObject({ kind: "CERTIFICATE", message: CERTIFICATE_MESSAGE });
    expect(native.readChunk).not.toHaveBeenCalled();
  });

  it("streams the body in pieces and a multi-byte character may be split between them", async () => {
    const line = JSON.stringify({ event: "result", ok: true, schema: "vt.test.v1", data: { text: "é€" } }) + "\n";
    const bytes = Buffer.from(line, "utf8");
    const cut = line.indexOf("€") + 1; // inside the 3-byte character
    const pieces = [bytes.subarray(0, cut), bytes.subarray(cut)];
    const { native } = fakeNative({ serverFp: FP });
    native.readChunk.mockResolvedValueOnce(pieces[0].toString("base64"));
    native.readChunk.mockResolvedValueOnce(pieces[1].toString("base64"));
    native.readChunk.mockResolvedValue(null);
    const pinnedFetch = createPinnedFetch(native, FP);

    const response = await pinnedFetch("https://10.0.0.5:8765/api/v1/cli/stream", {
      method: "POST",
      body: "{}",
    });
    const events: unknown[] = [];
    const envelope = await parseNdjsonStream(
      response.body as unknown as ReadableStream<Uint8Array>,
      (event) => events.push(event),
      () => undefined
    );

    expect(envelope.ok).toBe(true);
    expect(envelope.data).toEqual({ text: "é€" });
    expect(native.readChunk).toHaveBeenCalledTimes(2);
  });

  it("cancels the native request when the caller aborts before the answer", async () => {
    let release!: () => void;
    const { native } = fakeNative({ serverFp: FP });
    native.request.mockImplementation(
      () =>
        new Promise<PinnedHttpHead>((_resolve, reject) => {
          release = () => reject(Object.assign(new Error("cancelled"), { code: "ERR_ABORTED" }));
        })
    );
    native.cancel.mockImplementation(async (_id: string) => release());
    const pinnedFetch = createPinnedFetch(native, FP);
    const controller = new AbortController();

    const pending = pinnedFetch("https://10.0.0.5:8765/api/v1/cli", {
      method: "POST",
      body: "{}",
      signal: controller.signal,
    });
    await Promise.resolve();
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(native.cancel).toHaveBeenCalledTimes(1);
  });

  it("gives the same body stream on every read of body, so a check of body starts no second reader", async () => {
    const { native } = fakeNative({ serverFp: FP, chunks: ["one", "two"] });
    const response = await createPinnedFetch(native, FP)("https://10.0.0.5:8765/x", { method: "POST", body: "{}" });

    expect(response.body).toBe(response.body);
    const reader = (response.body as unknown as ReadableStream<Uint8Array>).getReader();
    const first = await reader.read();

    expect(Buffer.from(first.value as Uint8Array).toString()).toBe("one");
  });

  it("cancels the native request when the body stream is cancelled", async () => {
    const { native } = fakeNative({ serverFp: FP, chunks: ["a", "b"] });
    const pinnedFetch = createPinnedFetch(native, FP);
    const response = await pinnedFetch("https://10.0.0.5:8765/api/v1/cli/stream", { method: "POST", body: "{}" });

    const reader = (response.body as unknown as ReadableStream<Uint8Array>).getReader();
    await reader.read();
    await reader.cancel();

    expect(native.cancel).toHaveBeenCalledTimes(1);
  });

  it("returns a 3xx as the answer and never follows it", async () => {
    const { native, requests } = fakeNative({
      serverFp: FP,
      head: { status: 302, statusText: "Found", headers: { location: "https://elsewhere.invalid/" } },
    });
    const pinnedFetch = createPinnedFetch(native, FP);

    const response = await pinnedFetch("https://10.0.0.5:8765/api/v1/cli", { method: "POST", body: "{}" });

    expect(response.ok).toBe(false);
    expect(response.status).toBe(302);
    expect(requests).toHaveLength(1);
  });

  it("refuses a plain http address, a non-string body and a bad pin before the module is called", async () => {
    const { native } = fakeNative({ serverFp: FP });
    expect(() => createPinnedFetch(native, "not-a-pin")).toThrow(RemoteError);
    const pinnedFetch = createPinnedFetch(native, FP);

    await expect(pinnedFetch("http://10.0.0.5:8765/api/v1/cli", { method: "POST" })).rejects.toMatchObject({
      kind: "NETWORK",
    });
    await expect(
      pinnedFetch("https://10.0.0.5:8765/api/v1/cli", { method: "POST", body: new Uint8Array(2) as never })
    ).rejects.toThrow(TypeError);
    expect(native.request).not.toHaveBeenCalled();
  });

  it("maps other native failures to errors the transport turns into NETWORK and TIMEOUT", async () => {
    const { native } = fakeNative({ serverFp: FP });
    native.request.mockRejectedValueOnce(Object.assign(new Error("slow"), { code: "ERR_TIMEOUT" }));
    native.request.mockRejectedValueOnce(Object.assign(new Error("down"), { code: "ERR_NETWORK" }));
    const pinnedFetch = createPinnedFetch(native, FP);

    await expect(pinnedFetch("https://10.0.0.5:8765/x")).rejects.toMatchObject({ kind: "TIMEOUT" });
    await expect(pinnedFetch("https://10.0.0.5:8765/x")).rejects.toMatchObject({ message: "down" });
  });

  it("decodes base64 with and without padding", () => {
    expect(Array.from(base64ToBytes(""))).toEqual([]);
    expect(Buffer.from(base64ToBytes("aA==")).toString()).toBe("h");
    expect(Buffer.from(base64ToBytes("aGk")).toString()).toBe("hi");
    expect(Buffer.from(base64ToBytes(b64("héllo €"))).toString()).toBe("héllo €");
    expect(() => base64ToBytes("a$b")).toThrow();
  });

  it("finds no native module in jest, so the build is not pinning", () => {
    expect(getPinnedHttpNative()).toBeNull();
    expect(isPinningAvailable()).toBe(false);
    expect(isPinningAvailable(fakeNative({ serverFp: FP }).native)).toBe(true);
  });
});

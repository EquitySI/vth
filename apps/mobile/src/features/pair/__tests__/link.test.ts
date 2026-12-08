import {
  formatCodeInput,
  formatHostPort,
  normalizeCrockfordCode,
  parseAddress,
  parsePairLink,
} from "../link";

const FP = "0123456789abcdef".repeat(4);

describe("normalizeCrockfordCode", () => {
  it("normalizes Crockford codes correctly", () => {
    expect(normalizeCrockfordCode("abcd-efgh")).toBe("ABCDEFGH");
    expect(normalizeCrockfordCode("abcd efgh")).toBe("ABCDEFGH");
    expect(normalizeCrockfordCode("  ABCD--EFGH  ")).toBe("ABCDEFGH");
    // Crockford mapping: I -> 1, L -> 1, O -> 0
    expect(normalizeCrockfordCode("il01-cdef")).toBe("1101CDEF");
    expect(normalizeCrockfordCode("IL01-CDEF")).toBe("1101CDEF");
  });

  it("rejects codes that do not produce 8 valid Crockford characters", () => {
    expect(normalizeCrockfordCode("ABC")).toBeNull();
    expect(normalizeCrockfordCode("ABCDEFGHI")).toBeNull();
    // 'U' is excluded from Crockford Base32
    expect(normalizeCrockfordCode("ABCDEFGU")).toBeNull();
    expect(normalizeCrockfordCode("ABCDEFG@")).toBeNull();
    expect(normalizeCrockfordCode("ABCDEFG!")).toBeNull();
  });
});

describe("the code field (Spec 30 section 12.3)", () => {
  it.each([
    ["", ""],
    ["abc", "ABC"],
    ["abcd", "ABCD"],
    ["abcde", "ABCD-E"],
    ["ABCD-", "ABCD"],
    ["abcd efgh", "ABCD-EFGH"],
    ["il0o-cdef", "1100-CDEF"],
    ["ABCD-EFGHJK", "ABCD-EFGH"],
  ])("shows %j as %j", (typed, shown) => {
    expect(formatCodeInput(typed)).toBe(shown);
  });
});

describe("parsePairLink (Spec 30 sections 5.7 and 12.3)", () => {
  const long = "vtpair://127.0.0.1:8765?name=workstation&extra=";
  const exact512 = long + "a".repeat(512 - long.length);

  it.each([
    [
      "vtpair://192.168.1.100:8765?name=workstation",
      { host: "192.168.1.100", port: 8765, name: "workstation" },
    ],
    ["vtpair://192.168.1.100:8765", { host: "192.168.1.100", port: 8765, name: "192.168.1.100" }],
    ["vtpair://192.168.1.100:8765/", { host: "192.168.1.100", port: 8765, name: "192.168.1.100" }],
    ["vtpair://[::1]:8765?name=pc", { host: "::1", port: 8765, name: "pc" }],
    ["vtpair://[fd7a:115c:a1e0::1]:8765", { host: "fd7a:115c:a1e0::1", port: 8765, name: "fd7a:115c:a1e0::1" }],
    ["vtpair://mypc.local:8765", { host: "mypc.local", port: 8765, name: "mypc.local" }],
    ["VtPair://10.0.0.1:8765", { host: "10.0.0.1", port: 8765, name: "10.0.0.1" }],
    ["vtpair://h:8765?name=My%20PC%20%E2%9C%A8", { host: "h", port: 8765, name: "My PC ✨" }],
    [`vtpair://h:8765?fp=${FP}`, { host: "h", port: 8765, name: "h", fp: FP }],
    ["vtpair://h:8765?extra=1&foo=bar", { host: "h", port: 8765, name: "h" }],
    [exact512, { host: "127.0.0.1", port: 8765, name: "workstation" }],
  ])("reads %s", (input, expected) => {
    expect(parsePairLink(input)).toEqual(expected);
  });

  it.each(["ABCD-EFGH", "SHORT", "", "!!"])("ignores a code of %j", (code) => {
    expect(parsePairLink(`vtpair://h:8765?code=${code}&name=pc`)).toEqual({
      host: "h",
      port: 8765,
      name: "pc",
    });
  });

  it.each([
    exact512 + "x",
    "",
    "vtpair://h:0",
    "vtpair://h:65536",
    "vtpair://h",
    "vtpair://h:abc",
    "vtpair://:8765",
    "vtpair://::1:8765",
    "vtpair://[not-ipv6]:8765",
    "vtpair://user:pass@h:8765",
    "vtpair://h:8765/api",
    "vtpair://h:8765#section",
    "vtpair://h:8765?",
    "vtpair://h:8765?name=a&name=b",
    "vtpair://h:8765?code=A&code=A",
    "vtpair://h:8765?name=a&&x=1",
    "vtpair://h:8765?name",
    "vtpair://h:8765?name=bad%0Aname",
    "vtpair://h:8765?name=%E0%A4%A",
    "vtpair://h:8765?name=" + "a".repeat(65),
    "vtpair://h:8765?fp=1234",
    `vtpair://h:8765?fp=${FP.toUpperCase()}`,
    "http://h:8765",
    "https://h:8765",
  ])("refuses %j", (input) => {
    expect(parsePairLink(input)).toBeNull();
  });
});

describe("parseAddress: what the Pair screen accepts (Spec 30 section 12.3)", () => {
  const http = (host: string, port = 8765) => ({
    ok: true,
    target: { scheme: "http", host, port, name: null, fp: null },
  });

  it.each([
    "http://100.101.102.103:8765/pair",
    "http://100.101.102.103:8765/pair/",
    "http://100.101.102.103:8765",
    "http://100.101.102.103:8765/",
    "HTTP://100.101.102.103:8765/pair",
    "100.101.102.103:8765",
    "  100.101.102.103:8765  ",
  ])("reads %j as the HTTP target", (typed) => {
    expect(parseAddress(typed)).toEqual(http("100.101.102.103"));
  });

  it("reads an IPv6 address in brackets and a host name", () => {
    expect(parseAddress("http://[fd7a:115c:a1e0::1]:8765/pair")).toEqual(
      http("fd7a:115c:a1e0::1")
    );
    expect(parseAddress("workstation.local:9000")).toEqual(http("workstation.local", 9000));
  });

  it.each([
    "https://100.101.102.103:8765/pair",
    "https://100.101.102.103:8765/pair/",
    "https://100.101.102.103:8765",
    "https://100.101.102.103:8765/",
  ])("asks for the fingerprint of %j", (typed) => {
    expect(parseAddress(typed)).toEqual({ ok: false, kind: "HTTPS_NO_FP" });
  });

  it("reads an app link, with its name and fingerprint and without its code", () => {
    expect(parseAddress("vtpair://10.0.0.5:8765?code=ABCD-EFGH&name=pc")).toEqual({
      ok: true,
      target: { scheme: "http", host: "10.0.0.5", port: 8765, name: "pc", fp: null },
    });
    expect(parseAddress(`vtpair://10.0.0.5:8765?name=pc&fp=${FP}`)).toEqual({
      ok: true,
      target: { scheme: "https", host: "10.0.0.5", port: 8765, name: "pc", fp: FP },
    });
  });

  it.each([
    "",
    "pc",
    "100.101.102.103",
    "100.101.102.103:0",
    "100.101.102.103:65536",
    "300.1.1.1:8765",
    "fd7a::1:8765",
    "[zz::1]:8765",
    "h".repeat(254) + ":8765",
    "http://h:8765/pair?code=ABCD-EFGH",
    "http://h:8765/api",
    "http://user@h:8765",
    "http://h/pair",
    "ftp://h:8765",
    "https://h/pair",
    "vtpair://h",
  ])("answers BAD_ADDRESS for %j", (typed) => {
    expect(parseAddress(typed)).toEqual({ ok: false, kind: "BAD_ADDRESS" });
  });

  it("shows an IPv6 address in brackets", () => {
    expect(formatHostPort("::1", 8765)).toBe("[::1]:8765");
    expect(formatHostPort("h", 8765)).toBe("h:8765");
  });
});

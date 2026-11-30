import {
  parsePairLink,
  normalizeCrockfordCode,
  INVALID_LINK_MESSAGE,
  UNSUPPORTED_TLS_MESSAGE,
} from "../link";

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
    // Too short
    expect(normalizeCrockfordCode("ABC")).toBeNull();
    // Too long
    expect(normalizeCrockfordCode("ABCDEFGHI")).toBeNull();
    // 'U' is excluded from Crockford Base32
    expect(normalizeCrockfordCode("ABCDEFGU")).toBeNull();
    // Special symbols
    expect(normalizeCrockfordCode("ABCDEFG@")).toBeNull();
    expect(normalizeCrockfordCode("ABCDEFG!")).toBeNull();
  });
});

describe("parsePairLink table test (Spec 30 Section 5.7 & 6.10.1)", () => {
  interface TestCase {
    name: string;
    input: string;
    expected: {
      host: string;
      port: number;
      code: string;
      name: string;
      fp?: string;
    } | null;
  }

  const validHash = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

  // Build a 512-char valid link and a 513-char invalid link
  // Note: decoded name must be <= 64 chars
  const exact512Link =
    "vtpair://127.0.0.1:8765?code=ABCDEFGH&name=workstation&extra=" +
    "a".repeat(512 - "vtpair://127.0.0.1:8765?code=ABCDEFGH&name=workstation&extra=".length);
  const exact513Link = exact512Link + "x";

  const cases: TestCase[] = [
    // 1. Standard IPv4
    {
      name: "valid IPv4 standard",
      input: "vtpair://192.168.1.100:8765?code=ABCDEFGH&name=workstation",
      expected: {
        host: "192.168.1.100",
        port: 8765,
        code: "ABCDEFGH",
        name: "workstation",
      },
    },
    // 2. Trailing slash on path
    {
      name: "valid with trailing slash path",
      input: "vtpair://192.168.1.100:8765/?code=ABCDEFGH",
      expected: {
        host: "192.168.1.100",
        port: 8765,
        code: "ABCDEFGH",
        name: "192.168.1.100", // default to host
      },
    },
    // 3. IPv6 loopback in brackets
    {
      name: "valid IPv6 in brackets",
      input: "vtpair://[::1]:8765?code=ABCDEFGH",
      expected: {
        host: "::1",
        port: 8765,
        code: "ABCDEFGH",
        name: "::1",
      },
    },
    // 4. IPv6 link-local in brackets with name
    {
      name: "valid IPv6 link-local in brackets",
      input: "vtpair://[fe80::1]:8765?code=ABCDEFGH&name=laptop",
      expected: {
        host: "fe80::1",
        port: 8765,
        code: "ABCDEFGH",
        name: "laptop",
      },
    },
    // 5. Hostname / reg-name
    {
      name: "valid reg-name",
      input: "vtpair://mypc.local:8765?code=ABCDEFGH",
      expected: {
        host: "mypc.local",
        port: 8765,
        code: "ABCDEFGH",
        name: "mypc.local",
      },
    },
    // 6. Scheme case-insensitivity: uppercase
    {
      name: "valid scheme uppercase",
      input: "VTPAIR://10.0.0.1:8765?code=ABCDEFGH",
      expected: {
        host: "10.0.0.1",
        port: 8765,
        code: "ABCDEFGH",
        name: "10.0.0.1",
      },
    },
    // 7. Scheme case-insensitivity: mixed case
    {
      name: "valid scheme mixed case",
      input: "VtPair://10.0.0.1:8765?code=ABCDEFGH",
      expected: {
        host: "10.0.0.1",
        port: 8765,
        code: "ABCDEFGH",
        name: "10.0.0.1",
      },
    },
    // 8. Crockford normalization: lower case with dash
    {
      name: "valid Crockford normalization with dash and lower case",
      input: "vtpair://host:8765?code=abcd-efgh",
      expected: {
        host: "host",
        port: 8765,
        code: "ABCDEFGH",
        name: "host",
      },
    },
    // 9. Crockford normalization: I, L -> 1 and O -> 0
    {
      name: "valid Crockford character mappings I, L, O",
      input: "vtpair://host:8765?code=il10cdef",
      expected: {
        host: "host",
        port: 8765,
        code: "1110CDEF",
        name: "host",
      },
    },
    // 10. Percent-encoded UTF-8 name
    {
      name: "valid percent-encoded UTF-8 name",
      input: "vtpair://host:8765?code=ABCDEFGH&name=My%20PC%20%E2%9C%A8",
      expected: {
        host: "host",
        port: 8765,
        code: "ABCDEFGH",
        name: "My PC ✨",
      },
    },
    // 11. fp kept (64 lowercase hex characters)
    {
      name: "valid fp kept",
      input: `vtpair://host:8765?code=ABCDEFGH&fp=${validHash}`,
      expected: {
        host: "host",
        port: 8765,
        code: "ABCDEFGH",
        name: "host",
        fp: validHash,
      },
    },
    // 12. Extra query parameters ignored
    {
      name: "valid extra query parameters ignored",
      input: "vtpair://host:8765?code=ABCDEFGH&extra=123&foo=bar",
      expected: {
        host: "host",
        port: 8765,
        code: "ABCDEFGH",
        name: "host",
      },
    },
    // 13. Exactly 512 characters link accepted
    {
      name: "valid boundary 512-character link accepted",
      input: exact512Link,
      expected: {
        host: "127.0.0.1",
        port: 8765,
        code: "ABCDEFGH",
        name: "workstation",
      },
    },
    // 14. 513-character link rejected
    {
      name: "invalid 513-character link rejected",
      input: exact513Link,
      expected: null,
    },
    // 15. Port 0 rejected
    {
      name: "invalid port 0 rejected",
      input: "vtpair://h:0?code=ABCDEFGH",
      expected: null,
    },
    // 16. Port 65536 rejected
    {
      name: "invalid port 65536 rejected",
      input: "vtpair://h:65536?code=ABCDEFGH",
      expected: null,
    },
    // 17. Missing port rejected
    {
      name: "invalid missing port rejected",
      input: "vtpair://h?code=ABCDEFGH",
      expected: null,
    },
    // 18. Non-numeric port rejected
    {
      name: "invalid non-numeric port rejected",
      input: "vtpair://h:abc?code=ABCDEFGH",
      expected: null,
    },
    // 19. Duplicate code key rejected
    {
      name: "invalid duplicate code key rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&code=ABCDEFGH",
      expected: null,
    },
    // 20. Duplicate other key rejected
    {
      name: "invalid duplicate name key rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&name=pc1&name=pc2",
      expected: null,
    },
    // 21. Fragment (#) rejected
    {
      name: "invalid fragment rejected",
      input: "vtpair://host:8765?code=ABCDEFGH#section",
      expected: null,
    },
    // 22. Scheme http:// rejected
    {
      name: "invalid scheme http rejected",
      input: "http://host:8765?code=ABCDEFGH",
      expected: null,
    },
    // 23. Scheme https:// rejected
    {
      name: "invalid scheme https rejected",
      input: "https://host:8765?code=ABCDEFGH",
      expected: null,
    },
    // 24. Userinfo (@) rejected
    {
      name: "invalid userinfo rejected",
      input: "vtpair://user:pass@host:8765?code=ABCDEFGH",
      expected: null,
    },
    // 25. Path other than empty or / rejected
    {
      name: "invalid path rejected",
      input: "vtpair://host:8765/api?code=ABCDEFGH",
      expected: null,
    },
    // 26. Missing code parameter rejected
    {
      name: "invalid missing code rejected",
      input: "vtpair://host:8765?name=test",
      expected: null,
    },
    // 27. Code too short rejected
    {
      name: "invalid code too short rejected",
      input: "vtpair://host:8765?code=SHORT",
      expected: null,
    },
    // 28. Code too long rejected
    {
      name: "invalid code too long rejected",
      input: "vtpair://host:8765?code=ABCDEFGHIJ",
      expected: null,
    },
    // 29. Code with non-Crockford character U rejected
    {
      name: "invalid code with character U rejected",
      input: "vtpair://host:8765?code=ABCDEFGU",
      expected: null,
    },
    // 30. Decoded name with control character rejected
    {
      name: "invalid decoded name with control char newline rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&name=bad%0Aname",
      expected: null,
    },
    // 31. Decoded name longer than 64 characters rejected
    {
      name: "invalid name longer than 64 characters rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&name=" + "a".repeat(65),
      expected: null,
    },
    // 32. Unbracketed IPv6 rejected
    {
      name: "invalid unbracketed IPv6 rejected",
      input: "vtpair://::1:8765?code=ABCDEFGH",
      expected: null,
    },
    // 33. Empty host rejected
    {
      name: "invalid empty host rejected",
      input: "vtpair://:8765?code=ABCDEFGH",
      expected: null,
    },
    // 34. Empty string rejected
    {
      name: "invalid empty string rejected",
      input: "",
      expected: null,
    },
    // 35. Consecutive ampersands rejected
    {
      name: "invalid consecutive ampersands rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&&name=test",
      expected: null,
    },
    // 36. Query param missing value rejected
    {
      name: "invalid query param without equals rejected",
      input: "vtpair://host:8765?code",
      expected: null,
    },
    // 37. Invalid fp (not 64 lowercase hex) rejected
    {
      name: "invalid fp length rejected",
      input: "vtpair://host:8765?code=ABCDEFGH&fp=1234",
      expected: null,
    },
    {
      name: "invalid fp uppercase hex rejected",
      input: `vtpair://host:8765?code=ABCDEFGH&fp=${validHash.toUpperCase()}`,
      expected: null,
    },
  ];

  it(`runs table test with ${cases.length} cases (must be >= 20)`, () => {
    expect(cases.length).toBeGreaterThanOrEqual(20);

    for (const c of cases) {
      const actual = parsePairLink(c.input);
      if (c.expected === null) {
        expect(actual).toBeNull();
      } else {
        expect(actual).toEqual(c.expected);
      }
    }
  });

  it("exports expected user-facing error messages", () => {
    expect(INVALID_LINK_MESSAGE).toBe(
      "This is not a Vector Trading Harness pairing link"
    );
    expect(UNSUPPORTED_TLS_MESSAGE).toBe(
      "This PC uses an encrypted connection this app version does not support; update the app."
    );
  });
});

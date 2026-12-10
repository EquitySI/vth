import { classifyHost, getEncryptionBadge } from "../address";

describe("Address Classification and Encryption Badge (Spec 30 Section 6.7 & 6.10.1)", () => {
  const testMatrix = [
    { host: "127.0.0.1", expectedClass: "loopback", badge: "Loopback", color: "neutral", confirm: false },
    { host: "::1", expectedClass: "loopback", badge: "Loopback", color: "neutral", confirm: false },
    { host: "100.64.0.1", expectedClass: "vpn", badge: "VPN", color: "green", confirm: false },
    { host: "100.127.255.254", expectedClass: "vpn", badge: "VPN", color: "green", confirm: false },
    { host: "100.128.0.1", expectedClass: "public", badge: "Public address, not encrypted", color: "red", confirm: true },
    { host: "fd7a:115c:a1e0::1", expectedClass: "vpn", badge: "VPN", color: "green", confirm: false },
    { host: "10.0.0.5", expectedClass: "lan", badge: "LAN, not encrypted", color: "amber", confirm: false },
    { host: "172.31.0.1", expectedClass: "lan", badge: "LAN, not encrypted", color: "amber", confirm: false },
    { host: "172.32.0.1", expectedClass: "public", badge: "Public address, not encrypted", color: "red", confirm: true },
    { host: "192.168.1.20", expectedClass: "lan", badge: "LAN, not encrypted", color: "amber", confirm: false },
    { host: "169.254.1.1", expectedClass: "lan", badge: "LAN, not encrypted", color: "amber", confirm: false },
    { host: "fe80::1", expectedClass: "lan", badge: "LAN, not encrypted", color: "amber", confirm: false },
    { host: "8.8.8.8", expectedClass: "public", badge: "Public address, not encrypted", color: "red", confirm: true },
    { host: "pc.local", expectedClass: "name", badge: "Host name, not encrypted", color: "amber", confirm: false },
  ];

  testMatrix.forEach(({ host, expectedClass, badge, color, confirm }) => {
    it(`classifies ${host} as ${expectedClass} with badge "${badge}"`, () => {
      expect(classifyHost(host)).toBe(expectedClass);
      const badgeInfo = getEncryptionBadge(host, "http");
      expect(badgeInfo.badge).toBe(badge);
      expect(badgeInfo.color).toBe(color);
      expect(badgeInfo.requiresConfirm).toBe(confirm);
    });
  });

  it("classifies HTTPS with a saved fingerprint as Encrypted, not pinned regardless of host class", () => {
    const badgeInfo = getEncryptionBadge("8.8.8.8", "https", "ab".repeat(32));
    expect(badgeInfo.badge).toBe("Encrypted, not pinned");
    expect(badgeInfo.color).toBe("amber");
    expect(badgeInfo.requiresConfirm).toBe(false);
  });

  it("says Encrypted, pinned only for HTTPS with a valid fingerprint in a build with the module", () => {
    for (const host of ["127.0.0.1", "100.101.102.103", "192.168.1.20", "pc.local", "8.8.8.8"]) {
      const badgeInfo = getEncryptionBadge(host, "https", "ab".repeat(32), true);
      expect(badgeInfo.badge).toBe("Encrypted, pinned");
      expect(badgeInfo.color).toBe("green");
      expect(badgeInfo.requiresConfirm).toBe(false);
    }
    expect(getEncryptionBadge("8.8.8.8", "https", "ab".repeat(32), false).badge).toBe("Encrypted, not pinned");
    expect(getEncryptionBadge("8.8.8.8", "https", undefined, true).badge).toBe("Public address, not encrypted");
    expect(getEncryptionBadge("8.8.8.8", "https", "not-a-pin", true).badge).toBe("Public address, not encrypted");
    expect(getEncryptionBadge("100.101.102.103", "http", "ab".repeat(32), true).badge).toBe("VPN");
  });

  it("does not call an HTTPS target pinned without a valid fingerprint", () => {
    expect(getEncryptionBadge("8.8.8.8", "https").badge).toBe(
      "Public address, not encrypted"
    );
    expect(getEncryptionBadge("8.8.8.8", "https", "not-a-pin").badge).toBe(
      "Public address, not encrypted"
    );
  });
});

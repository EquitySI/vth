import { hasPinnedFingerprint, isPinningAvailable } from "../api/tls";

export type HostClass = "loopback" | "vpn" | "lan" | "name" | "public";

export interface EncryptionBadge {
  badge: string;
  subtitle?: string;
  color: "neutral" | "green" | "amber" | "red";
  requiresConfirm: boolean;
}

/**
 * Classifies a target host into one of: loopback, vpn, lan, name, public.
 * Mirrors Spec 30 Section 5.2 for IP literals and returns 'name' for host names.
 */
export function classifyHost(host: string): HostClass {
  const clean = host.trim().replace(/^\[|\]$/g, "").toLowerCase();
  if (!clean) return "name";

  // Check IPv4
  const ipv4Regex = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
  const ipv4Match = clean.match(ipv4Regex);
  if (ipv4Match) {
    const o1 = Number(ipv4Match[1]);
    const o2 = Number(ipv4Match[2]);
    const o3 = Number(ipv4Match[3]);
    const o4 = Number(ipv4Match[4]);

    if (o1 <= 255 && o2 <= 255 && o3 <= 255 && o4 <= 255) {
      // 127.0.0.0/8
      if (o1 === 127) {
        return "loopback";
      }
      // 100.64.0.0/10 (100.64.0.0 - 100.127.255.255)
      if (o1 === 100 && o2 >= 64 && o2 <= 127) {
        return "vpn";
      }
      // LAN: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16
      if (
        o1 === 10 ||
        (o1 === 172 && o2 >= 16 && o2 <= 31) ||
        (o1 === 192 && o2 === 168) ||
        (o1 === 169 && o2 === 254)
      ) {
        return "lan";
      }
      // Every other IPv4
      return "public";
    }
  }

  // Check IPv6 (contains at least one ':')
  if (clean.includes(":")) {
    if (clean === "::1" || clean === "0:0:0:0:0:0:0:1") {
      return "loopback";
    }

    // Expand / check prefixes
    // fd7a:115c:a1e0::/48
    if (clean.startsWith("fd7a:115c:a1e0:") || clean === "fd7a:115c:a1e0::") {
      return "vpn";
    }

    // fe80::/10 (fe80 to febf)
    const fePrefix = /^fe[89ab]/;
    if (fePrefix.test(clean)) {
      return "lan";
    }

    // fc00::/7 (fc00:: to fdff::, other than the specific vpn prefix)
    if (clean.startsWith("fc") || clean.startsWith("fd")) {
      return "lan";
    }

    return "public";
  }

  // Not an IP literal: host name
  return "name";
}

export function getEncryptionBadge(
  host: string,
  scheme: "http" | "https" = "http",
  fp?: string,
  pinningAvailable: boolean = isPinningAvailable()
): EncryptionBadge {
  if (hasPinnedFingerprint(scheme, fp)) {
    if (pinningAvailable) {
      // The native module of this build accepts the server only when its certificate hashes to `fp`.
      return {
        badge: "Encrypted, pinned",
        color: "green",
        requiresConfirm: false,
      };
    }
    return {
      // Without the module (Expo Go, a build made without it) nothing checks the fingerprint against
      // the certificate, so it must not claim the certificate is pinned.
      badge: "Encrypted, not pinned",
      subtitle: "This device keeps the fingerprint but cannot check it yet; prefer a VPN",
      color: "amber",
      requiresConfirm: false,
    };
  }

  const hostClass = classifyHost(host);
  switch (hostClass) {
    case "loopback":
      return {
        badge: "Loopback",
        color: "neutral",
        requiresConfirm: false,
      };
    case "vpn":
      return {
        badge: "VPN",
        subtitle: "Encrypted by your VPN",
        color: "green",
        requiresConfirm: false,
      };
    case "lan":
      return {
        badge: "LAN, not encrypted",
        subtitle: "Anyone on this network can read the traffic. Use a VPN address.",
        color: "amber",
        requiresConfirm: false,
      };
    case "name":
      return {
        badge: "Host name, not encrypted",
        color: "amber",
        requiresConfirm: false,
      };
    case "public":
      return {
        badge: "Public address, not encrypted",
        color: "red",
        requiresConfirm: true,
      };
  }
}

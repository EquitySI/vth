"""Address classification and auto-selection for remote server mode (Spec 30 §5.2, §5.3)."""

from __future__ import annotations

import contextlib
import ipaddress
import socket
from collections.abc import Callable

# Network definitions for address classification (Spec 30 §5.2 Table 5.2)
IPV4_LOOPBACK = ipaddress.IPv4Network("127.0.0.0/8")
IPV6_LOOPBACK = ipaddress.IPv6Address("::1")

IPV4_VPN = ipaddress.IPv4Network("100.64.0.0/10")
IPV6_VPN = ipaddress.IPv6Network("fd7a:115c:a1e0::/48")

IPV4_RFC1918 = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)
IPV4_LINK_LOCAL = ipaddress.IPv4Network("169.254.0.0/16")

IPV6_ULA = ipaddress.IPv6Network("fc00::/7")
IPV6_LINK_LOCAL = ipaddress.IPv6Network("fe80::/10")

IPV4_MULTICAST = ipaddress.IPv4Network("224.0.0.0/4")
IPV4_RESERVED = ipaddress.IPv4Network("240.0.0.0/4")
IPV4_BROADCAST = ipaddress.IPv4Address("255.255.255.255")

IPV4_ANY = ipaddress.IPv4Address("0.0.0.0")  # noqa: S104
IPV6_ANY = ipaddress.IPv6Address("::")

BANNER_NETWORK_LINES: dict[str, str] = {
    "loopback": "loopback: only this computer can connect",
    "vpn": "VPN address: traffic is encrypted by the VPN",
    "lan": "LAN address: traffic is NOT encrypted; prefer a VPN address",
    "any": "all interfaces: traffic is NOT encrypted",
    "public": "PUBLIC address: anyone who reaches it can try to connect; traffic is NOT encrypted",
}


def classify(ip: str) -> str:
    """Classify an IP string into loopback, vpn, lan, any, public, or invalid (Spec 30 §5.2).

    Pure function over ipaddress.
    """
    clean_ip = ip.strip()
    try:
        addr = ipaddress.ip_address(clean_ip)
    except ValueError:
        return "invalid"

    if isinstance(addr, ipaddress.IPv4Address):
        if addr in IPV4_MULTICAST or addr in IPV4_RESERVED or addr == IPV4_BROADCAST:
            return "invalid"
        if addr == IPV4_ANY:
            return "any"
        if addr in IPV4_LOOPBACK:
            return "loopback"
        if addr in IPV4_VPN:
            return "vpn"
        if any(addr in net for net in IPV4_RFC1918) or addr in IPV4_LINK_LOCAL:
            return "lan"
        return "public"

    if isinstance(addr, ipaddress.IPv6Address):
        if addr.is_multicast:
            return "invalid"
        if addr == IPV6_ANY:
            return "any"
        if addr == IPV6_LOOPBACK:
            return "loopback"
        if addr in IPV6_VPN:
            return "vpn"
        if addr in IPV6_ULA or addr in IPV6_LINK_LOCAL:
            return "lan"
        return "public"

    return "invalid"


def get_default_route_ip() -> str | None:
    """Find the default-route outbound address by connecting a UDP socket (Spec 30 §5.3)."""
    with contextlib.suppress(Exception), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        if ip and ip != "0.0.0.0":  # noqa: S104
            return str(ip)
    return None


def get_interface_addresses() -> list[tuple[str, str]]:
    """Return (interface name, address) for all addresses on up interfaces (Spec 30 §5.3)."""
    import ifaddr

    results: list[tuple[str, str]] = []
    with contextlib.suppress(Exception):
        for adapter in ifaddr.get_adapters():
            for ip_info in adapter.ips:
                ip = ip_info.ip
                # IPv6 in ifaddr is (ip_str, flowinfo, scopeid)
                ip_str = ip[0] if isinstance(ip, tuple) else str(ip)
                results.append((adapter.name, ip_str))
    return results


def auto_select_address(
    lister: Callable[[], list[tuple[str, str]]] = get_interface_addresses,
    default_route_fn: Callable[[], str | None] = get_default_route_ip,
) -> tuple[str, list[tuple[str, str]]]:
    """Select the best address under --host auto according to Spec 30 §5.3.

    Order:
    1. vpn addresses, IPv4 before IPv6, then by numeric address.
    2. The default-route address, if it is lan.
    3. Other lan addresses: RFC 1918 IPv4, then ULA, then link-local;
       within each by numeric address.
    4. 127.0.0.1.

    Returns (chosen_ip, all_candidates_with_classes).
    """
    candidates_raw = lister()
    # Deduplicate while preserving order, skipping invalid/any addresses
    seen: set[str] = set()
    valid_candidates: list[tuple[str, str]] = []
    for _iface, addr in candidates_raw:
        clean = addr.strip()
        if clean in seen:
            continue
        cls = classify(clean)
        if cls in ("vpn", "lan", "loopback", "public"):
            seen.add(clean)
            valid_candidates.append((clean, cls))

    # Ensure 127.0.0.1 is in candidates if not already present
    if "127.0.0.1" not in seen:
        valid_candidates.append(("127.0.0.1", "loopback"))
        seen.add("127.0.0.1")

    # 1. VPN addresses
    vpn_candidates = [ip for ip, cls in valid_candidates if cls == "vpn"]
    if vpn_candidates:
        vpn_v4: list[tuple[int, str]] = []
        vpn_v6: list[tuple[int, str]] = []
        for ip in vpn_candidates:
            addr_obj = ipaddress.ip_address(ip)
            if addr_obj.version == 4:
                vpn_v4.append((int(addr_obj), ip))
            else:
                vpn_v6.append((int(addr_obj), ip))
        if vpn_v4:
            vpn_v4.sort(key=lambda t: t[0])
            return vpn_v4[0][1], valid_candidates
        if vpn_v6:
            vpn_v6.sort(key=lambda t: t[0])
            return vpn_v6[0][1], valid_candidates

    # 2. Default route if lan
    def_route = default_route_fn()
    if def_route and classify(def_route) == "lan":
        return def_route, valid_candidates

    # 3. Other lan addresses
    lan_candidates = [ip for ip, cls in valid_candidates if cls == "lan"]
    if lan_candidates:
        rfc1918_v4: list[tuple[int, str]] = []
        ula_v6: list[tuple[int, str]] = []
        link_local: list[tuple[int, int, str]] = []  # (version, numeric, ip)
        for ip in lan_candidates:
            addr_obj = ipaddress.ip_address(ip)
            if isinstance(addr_obj, ipaddress.IPv4Address):
                if any(addr_obj in net for net in IPV4_RFC1918):
                    rfc1918_v4.append((int(addr_obj), ip))
                elif addr_obj in IPV4_LINK_LOCAL:
                    link_local.append((4, int(addr_obj), ip))
            elif isinstance(addr_obj, ipaddress.IPv6Address):
                if addr_obj in IPV6_ULA:
                    ula_v6.append((int(addr_obj), ip))
                elif addr_obj in IPV6_LINK_LOCAL:
                    link_local.append((6, int(addr_obj), ip))

        if rfc1918_v4:
            rfc1918_v4.sort(key=lambda t: t[0])
            return rfc1918_v4[0][1], valid_candidates
        if ula_v6:
            ula_v6.sort(key=lambda t: t[0])
            return ula_v6[0][1], valid_candidates
        if link_local:
            link_local.sort(key=lambda t: (t[0], t[1]))
            return link_local[0][2], valid_candidates

    # 4. Fallback: 127.0.0.1
    return "127.0.0.1", valid_candidates


__all__ = [
    "BANNER_NETWORK_LINES",
    "auto_select_address",
    "classify",
    "get_default_route_ip",
    "get_interface_addresses",
]

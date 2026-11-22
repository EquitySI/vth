"""Tests for remote address classification and auto-selection (Spec 30 §5.2, §5.3)."""

from __future__ import annotations

import pytest

from vector_trading.services.remote.address import (
    BANNER_NETWORK_LINES,
    auto_select_address,
    classify,
)


@pytest.mark.parametrize(
    ("ip", "expected_class"),
    [
        # Loopback
        ("127.0.0.1", "loopback"),
        ("127.0.0.2", "loopback"),
        ("127.255.255.254", "loopback"),
        ("::1", "loopback"),
        # VPN (Tailscale CGNAT and ULA prefix)
        ("100.64.0.1", "vpn"),
        ("100.100.100.100", "vpn"),
        ("100.127.255.254", "vpn"),
        ("fd7a:115c:a1e0::1", "vpn"),
        ("fd7a:115c:a1e0:1234:5678::1", "vpn"),
        # LAN (RFC 1918, link-local, ULA, IPv6 link-local)
        ("10.0.0.1", "lan"),
        ("10.255.255.254", "lan"),
        ("172.16.0.1", "lan"),
        ("172.31.255.254", "lan"),
        ("192.168.1.1", "lan"),
        ("192.168.254.254", "lan"),
        ("169.254.1.1", "lan"),  # IPv4 link-local
        ("fc00::1", "lan"),  # ULA
        ("fd00::1", "lan"),  # ULA (non-vpn)
        ("fe80::1", "lan"),  # IPv6 link-local
        ("fe80::9c8c:c0c5:4e55:a5ac", "lan"),
        # Any
        ("0.0.0.0", "any"),  # noqa: S104
        ("::", "any"),
        # Public
        ("203.0.113.19", "public"),
        ("8.8.8.8", "public"),
        ("1.1.1.1", "public"),
        ("2001:db8::1", "public"),
        # Invalid
        ("224.0.0.1", "invalid"),  # IPv4 multicast
        ("239.255.255.250", "invalid"),  # IPv4 multicast
        ("ff02::1", "invalid"),  # IPv6 multicast
        ("255.255.255.255", "invalid"),  # Broadcast
        ("240.0.0.1", "invalid"),  # Reserved
        ("localhost", "invalid"),  # Hostname
        ("example.com", "invalid"),  # Hostname
        ("999.999.999.999", "invalid"),  # Garbage
        ("not-an-ip", "invalid"),  # Garbage
        ("", "invalid"),  # Empty
    ],
)
def test_address_classification_table(ip: str, expected_class: str) -> None:
    assert classify(ip) == expected_class


def test_banner_network_lines_coverage() -> None:
    for cls in ("loopback", "vpn", "lan", "any", "public"):
        assert cls in BANNER_NETWORK_LINES
        line = BANNER_NETWORK_LINES[cls]
        assert isinstance(line, str)
        assert len(line) > 0


def test_auto_select_prefers_vpn_v4_then_v6_by_numeric() -> None:
    # Multiple VPN addresses: v4 before v6, sorted numerically
    mock_addrs = [
        ("tailscale0", "fd7a:115c:a1e0::2"),
        ("tailscale0", "100.100.0.50"),
        ("tailscale0", "100.64.0.10"),  # Lowest numeric IPv4
        ("tailscale0", "fd7a:115c:a1e0::1"),  # Lowest numeric IPv6
        ("eth0", "192.168.1.100"),
    ]
    chosen, _candidates = auto_select_address(
        lister=lambda: mock_addrs,
        default_route_fn=lambda: "192.168.1.100",
    )
    assert chosen == "100.64.0.10"

    # Only IPv6 VPN: lowest numeric IPv6
    mock_addrs_v6 = [
        ("tailscale0", "fd7a:115c:a1e0::2"),
        ("tailscale0", "fd7a:115c:a1e0::1"),
        ("eth0", "192.168.1.100"),
    ]
    chosen_v6, _ = auto_select_address(
        lister=lambda: mock_addrs_v6,
        default_route_fn=lambda: "192.168.1.100",
    )
    assert chosen_v6 == "fd7a:115c:a1e0::1"


def test_auto_select_prefers_default_route_lan_over_other_lan() -> None:
    mock_addrs = [
        ("eth1", "10.0.0.5"),  # Lower numeric than default route
        ("eth0", "192.168.1.100"),  # Default route
        ("docker0", "172.17.0.1"),
    ]
    chosen, _ = auto_select_address(
        lister=lambda: mock_addrs,
        default_route_fn=lambda: "192.168.1.100",
    )
    assert chosen == "192.168.1.100"


def test_auto_select_fallback_to_other_lan_in_order() -> None:
    # No VPN, default route is None or not LAN
    mock_addrs = [
        ("eth1", "192.168.1.50"),
        ("eth0", "10.0.0.5"),  # Lowest numeric RFC1918
        ("eth2", "172.16.0.1"),
        ("eth3", "fe80::1"),  # Link-local
    ]
    chosen, _ = auto_select_address(
        lister=lambda: mock_addrs,
        default_route_fn=lambda: None,
    )
    assert chosen == "10.0.0.5"

    # Only ULA and link-local: ULA wins over link-local
    mock_addrs_ula = [
        ("eth3", "fe80::1"),
        ("eth2", "fc00::5"),
        ("eth1", "fc00::2"),  # Lowest numeric ULA
    ]
    chosen_ula, _ = auto_select_address(
        lister=lambda: mock_addrs_ula,
        default_route_fn=lambda: None,
    )
    assert chosen_ula == "fc00::2"


def test_auto_select_fallback_to_loopback() -> None:
    mock_addrs = [
        ("lo", "127.0.0.1"),
        ("eth0", "203.0.113.5"),  # Public address (not LAN or VPN)
    ]
    chosen, candidates = auto_select_address(
        lister=lambda: mock_addrs,
        default_route_fn=lambda: "203.0.113.5",  # Public
    )
    assert chosen == "127.0.0.1"
    assert ("127.0.0.1", "loopback") in candidates

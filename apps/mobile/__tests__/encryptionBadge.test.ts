import { classifyHost } from '../src/api/client';

describe('Encryption Badge Rules', () => {
  describe('Loopback hosts', () => {
    test.each(['localhost', '::1', '127.0.0.1', '127.0.0.2', '127.10.20.30'])(
      'identifies %s as loopback (encrypted)',
      (host) => {
        const badge = classifyHost(host);
        expect(badge.type).toBe('loopback');
        expect(badge.encrypted).toBe(true);
        expect(badge.label).toBe('Loopback');
      }
    );
  });

  describe('VPN (100.64.0.0/10) hosts', () => {
    test.each([
      '100.64.0.1',
      '100.64.1.2',
      '100.100.50.25',
      '100.115.92.1',
      '100.127.255.254',
      '100.127.0.1',
    ])('identifies %s as VPN (encrypted)', (host) => {
      const badge = classifyHost(host);
      expect(badge.type).toBe('vpn');
      expect(badge.encrypted).toBe(true);
      expect(badge.label).toBe('VPN (Encrypted)');
    });

    test.each(['100.63.255.255', '100.128.0.1', '100.0.0.1', '100.200.1.1'])(
      'identifies %s outside 100.64.0.0/10 as unencrypted',
      (host) => {
        const badge = classifyHost(host);
        expect(badge.type).not.toBe('vpn');
        expect(badge.encrypted).toBe(false);
      }
    );
  });

  describe('LAN (Private network) hosts', () => {
    test.each([
      '192.168.1.1',
      '192.168.0.100',
      '192.168.254.254',
      '10.0.0.1',
      '10.10.10.10',
      '10.255.255.254',
      '172.16.0.1',
      '172.20.1.2',
      '172.31.255.254',
    ])('identifies %s as LAN (not encrypted)', (host) => {
      const badge = classifyHost(host);
      expect(badge.type).toBe('lan');
      expect(badge.encrypted).toBe(false);
      expect(badge.label).toBe('LAN (Not Encrypted)');
    });

    test.each(['172.15.255.255', '172.32.0.1', '192.167.1.1', '192.169.1.1'])(
      'identifies %s outside private ranges as unencrypted',
      (host) => {
        const badge = classifyHost(host);
        expect(badge.type).toBe('unencrypted');
        expect(badge.encrypted).toBe(false);
      }
    );
  });

  describe('Public / Other hosts', () => {
    test.each(['example.com', '8.8.8.8', '1.1.1.1', 'my-pc.tailscale.net'])(
      'identifies %s as unencrypted by default',
      (host) => {
        const badge = classifyHost(host);
        expect(badge.encrypted).toBe(false);
        expect(badge.label).toBe('Not Encrypted');
      }
    );
  });
});

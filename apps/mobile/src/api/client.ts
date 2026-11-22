import { connectionStore, ConnectionStore } from './connectionStore';
import { TransportError } from './transport';
import type {
  ConnectionInfo,
  EncryptionBadgeInfo,
  MeResponse,
  PairResponse,
} from './types';

export function classifyHost(host: string): EncryptionBadgeInfo {
  const trimmed = host.trim().toLowerCase();

  // 1. Loopback
  if (
    trimmed === 'localhost' ||
    trimmed === '::1' ||
    trimmed.startsWith('127.')
  ) {
    return {
      type: 'loopback',
      label: 'Loopback',
      encrypted: true,
      description: 'Local loopback connection',
    };
  }

  // Check IPv4 pattern: A.B.C.D
  const ipv4Regex = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;
  const match = trimmed.match(ipv4Regex);
  if (match) {
    const [, o1s, o2s, o3s, o4s] = match;
    const o1 = Number(o1s);
    const o2 = Number(o2s);
    const o3 = Number(o3s);
    const o4 = Number(o4s);

    if (o1 <= 255 && o2 <= 255 && o3 <= 255 && o4 <= 255) {
      // 2. VPN: 100.64.0.0/10 (Tailscale / Carrier Grade NAT: 100.64.0.0 to 100.127.255.255)
      if (o1 === 100 && o2 >= 64 && o2 <= 127) {
        return {
          type: 'vpn',
          label: 'VPN (Encrypted)',
          encrypted: true,
          description: 'Encrypted private network (100.64.0.0/10)',
        };
      }

      // 3. LAN: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16
      if (
        o1 === 10 ||
        (o1 === 172 && o2 >= 16 && o2 <= 31) ||
        (o1 === 192 && o2 === 168)
      ) {
        return {
          type: 'lan',
          label: 'LAN (Not Encrypted)',
          encrypted: false,
          description: 'Local area network without transport encryption',
        };
      }
    }
  }

  // 4. Default / Other
  return {
    type: 'unencrypted',
    label: 'Not Encrypted',
    encrypted: false,
    description: 'Connection is not encrypted',
  };
}

export async function pair(
  host: string,
  port: number,
  code: string,
  deviceName: string,
  platform: 'ios' | 'android',
  options?: { fetchFn?: typeof fetch; store?: ConnectionStore }
): Promise<PairResponse> {
  const fetchFn = options?.fetchFn || globalThis.fetch;
  const store = options?.store || connectionStore;
  const base = `http://${host}:${port}`;

  const cleanCode = code.replace(/[-\s]/g, '').toUpperCase();

  let response: Response;
  try {
    response = await fetchFn(`${base}/api/v1/remote/pair`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        code: cleanCode,
        device_name: deviceName,
        platform,
      }),
    });
  } catch (err: any) {
    throw new TransportError('NETWORK_ERROR', err.message || 'Failed to reach host');
  }

  if (response.status === 401) {
    throw new TransportError('PAIR_CODE_INVALID', 'Pairing code is invalid, expired, or already used');
  }

  if (response.status === 429) {
    throw new TransportError('PAIR_RATE_LIMITED', 'Too many failed pairing attempts. Please wait 60s.');
  }

  if (!response.ok) {
    let errData: any = null;
    try {
      errData = await response.json();
    } catch {
      // ignore
    }
    const errCode = errData?.error?.code || 'PAIR_FAILED';
    const msg = errData?.error?.message || `Pairing failed with status ${response.status}`;
    throw new TransportError(errCode, msg, errData?.error?.details);
  }

  const data = (await response.json()) as PairResponse;

  await store.saveConnection({
    host,
    port,
    token: data.token,
    deviceId: data.device_id,
    serverName: data.server.name,
    scope: data.scope,
  });

  return data;
}

export async function me(
  options?: { connection?: ConnectionInfo | null; fetchFn?: typeof fetch; store?: ConnectionStore }
): Promise<MeResponse> {
  const store = options?.store || connectionStore;
  const connection = options?.connection ?? (await store.getConnection());
  if (!connection) {
    throw new TransportError('UNAUTHORIZED', 'No active pairing');
  }

  const fetchFn = options?.fetchFn || globalThis.fetch;
  const base = `http://${connection.host}:${connection.port}`;

  let response: Response;
  try {
    response = await fetchFn(`${base}/api/v1/remote/me`, {
      method: 'GET',
      headers: {
        authorization: `Bearer ${connection.token}`,
        'content-type': 'application/json',
      },
    });
  } catch (err: any) {
    throw new TransportError('NETWORK_ERROR', err.message || 'Failed to reach server');
  }

  if (response.status === 401) {
    await store.clearConnection();
    throw new TransportError('UNAUTHORIZED', 'Device token revoked or unknown');
  }

  if (!response.ok) {
    throw new TransportError('NETWORK_ERROR', `Request to /me failed (${response.status})`);
  }

  return (await response.json()) as MeResponse;
}

export async function unpair(
  options?: { connection?: ConnectionInfo | null; fetchFn?: typeof fetch; store?: ConnectionStore }
): Promise<void> {
  const store = options?.store || connectionStore;
  const connection = options?.connection ?? (await store.getConnection());

  if (connection) {
    const fetchFn = options?.fetchFn || globalThis.fetch;
    const base = `http://${connection.host}:${connection.port}`;
    try {
      await fetchFn(`${base}/api/v1/remote/unpair`, {
        method: 'POST',
        headers: {
          authorization: `Bearer ${connection.token}`,
          'content-type': 'application/json',
        },
      });
    } catch {
      // Ignore network errors on unpair: local credentials must be cleared regardless
    }
  }

  await store.clearConnection();
}

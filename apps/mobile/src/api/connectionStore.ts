import * as SecureStore from 'expo-secure-store';
import type { ConnectionInfo } from './types';

const STORAGE_KEY = 'vt_remote_connection';

export class ConnectionStore {
  async getConnection(): Promise<ConnectionInfo | null> {
    try {
      const raw = await SecureStore.getItemAsync(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (
        typeof parsed.host === 'string' &&
        typeof parsed.port === 'number' &&
        typeof parsed.token === 'string' &&
        typeof parsed.deviceId === 'string' &&
        typeof parsed.serverName === 'string'
      ) {
        return parsed as ConnectionInfo;
      }
      return null;
    } catch {
      // Never log sensitive tokens or storage errors
      return null;
    }
  }

  async saveConnection(info: ConnectionInfo): Promise<boolean> {
    try {
      const serialized = JSON.stringify({
        host: info.host,
        port: info.port,
        token: info.token,
        deviceId: info.deviceId,
        serverName: info.serverName,
        scope: info.scope || 'mobile',
      });
      await SecureStore.setItemAsync(STORAGE_KEY, serialized);
      return true;
    } catch {
      // Never log sensitive tokens or storage errors
      return false;
    }
  }

  async clearConnection(): Promise<boolean> {
    try {
      await SecureStore.deleteItemAsync(STORAGE_KEY);
      return true;
    } catch {
      return false;
    }
  }
}

export const connectionStore = new ConnectionStore();

import * as SecureStore from "expo-secure-store";
import { RemoteError } from "../api/errors";
import { normalizeFingerprint } from "../api/tls";

export interface Pairing {
  scheme: "http" | "https";
  host: string;
  port: number;
  fp?: string;
  token: string;
  deviceId: string;
  deviceName: string;
  serverName: string;
  serverVersion: string;
  homeLabel: string;
  pairedAt: string;
}

export const STORAGE_KEY = "vt.pairing.v1";

const SECURE_STORE_OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
};

function isValidPairing(obj: unknown): obj is Pairing {
  if (typeof obj !== "object" || obj === null) return false;
  const p = obj as Record<string, unknown>;
  const validFingerprint =
    p.scheme !== "https" ||
    (typeof p.fp === "string" && normalizeFingerprint(p.fp) !== null);
  return (
    (p.scheme === "http" || p.scheme === "https") &&
    validFingerprint &&
    typeof p.host === "string" &&
    p.host.length > 0 &&
    typeof p.port === "number" &&
    p.port >= 1 &&
    p.port <= 65535 &&
    typeof p.token === "string" &&
    p.token.length > 0 &&
    typeof p.deviceId === "string" &&
    p.deviceId.length > 0 &&
    typeof p.deviceName === "string" &&
    typeof p.serverName === "string" &&
    typeof p.serverVersion === "string" &&
    typeof p.homeLabel === "string" &&
    typeof p.pairedAt === "string"
  );
}

export class ConnectionStore {
  async load(): Promise<Pairing | null> {
    try {
      const raw = await SecureStore.getItemAsync(STORAGE_KEY, SECURE_STORE_OPTIONS);
      if (!raw) return null;

      let parsed: unknown;
      try {
        parsed = JSON.parse(raw);
      } catch {
        // Invalid JSON: delete and return null
        await SecureStore.deleteItemAsync(STORAGE_KEY, SECURE_STORE_OPTIONS);
        return null;
      }

      if (!isValidPairing(parsed)) {
        await SecureStore.deleteItemAsync(STORAGE_KEY, SECURE_STORE_OPTIONS);
        return null;
      }

      return parsed;
    } catch (err: any) {
      if (err instanceof RemoteError) throw err;
      throw new RemoteError("SERVER", "secure storage failed");
    }
  }

  async save(pairing: Pairing): Promise<void> {
    try {
      const serialized = JSON.stringify(pairing);
      await SecureStore.setItemAsync(STORAGE_KEY, serialized, SECURE_STORE_OPTIONS);
    } catch (err: any) {
      if (err instanceof RemoteError) throw err;
      throw new RemoteError("SERVER", "secure storage failed");
    }
  }

  async clear(): Promise<void> {
    try {
      await SecureStore.deleteItemAsync(STORAGE_KEY, SECURE_STORE_OPTIONS);
    } catch (err: any) {
      if (err instanceof RemoteError) throw err;
      throw new RemoteError("SERVER", "secure storage failed");
    }
  }
}

export const connectionStore = new ConnectionStore();

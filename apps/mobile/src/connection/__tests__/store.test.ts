import * as SecureStore from "expo-secure-store";
import { ConnectionStore, STORAGE_KEY, type Pairing } from "../store";
import { RemoteError } from "../../api/errors";

jest.mock("expo-secure-store");

describe("ConnectionStore (Spec 30 Section 6.5)", () => {
  let store: ConnectionStore;
  let mockStorage: Record<string, string> = {};

  const validPairing: Pairing = {
    scheme: "http",
    host: "192.168.1.10",
    port: 8765,
    token: "secret-token-xyz-123",
    deviceId: "d_abc123",
    deviceName: "Alex's Phone",
    serverName: "workstation",
    serverVersion: "0.1.0",
    homeLabel: "trading",
    pairedAt: "2026-11-22T04:30:00Z",
  };

  beforeEach(() => {
    mockStorage = {};
    store = new ConnectionStore();
    jest.clearAllMocks();

    (SecureStore.getItemAsync as jest.Mock).mockImplementation(
      async (key: string) => mockStorage[key] || null
    );
    (SecureStore.setItemAsync as jest.Mock).mockImplementation(
      async (key: string, value: string) => {
        mockStorage[key] = value;
      }
    );
    (SecureStore.deleteItemAsync as jest.Mock).mockImplementation(
      async (key: string) => {
        delete mockStorage[key];
      }
    );
  });

  it("saves and loads a valid pairing with AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY", async () => {
    await store.save(validPairing);

    expect(SecureStore.setItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      JSON.stringify(validPairing),
      expect.objectContaining({
        keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
      })
    );

    const loaded = await store.load();
    expect(loaded).toEqual(validPairing);
    expect(SecureStore.getItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      expect.objectContaining({
        keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
      })
    );
  });

  it("returns null when no pairing is stored", async () => {
    const loaded = await store.load();
    expect(loaded).toBeNull();
  });

  it("returns null and deletes stored key when value is malformed JSON", async () => {
    mockStorage[STORAGE_KEY] = "not-json-content{{{";

    const loaded = await store.load();
    expect(loaded).toBeNull();
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      expect.objectContaining({
        keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
      })
    );
    expect(mockStorage[STORAGE_KEY]).toBeUndefined();
  });

  it("returns null and deletes stored key when required fields are missing", async () => {
    mockStorage[STORAGE_KEY] = JSON.stringify({
      host: "127.0.0.1",
      token: "xyz",
      // missing scheme, port, deviceId, etc.
    });

    const loaded = await store.load();
    expect(loaded).toBeNull();
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      expect.anything()
    );
  });

  it("returns null and deletes an HTTPS pairing without a valid fingerprint", async () => {
    const httpsPairing = { ...validPairing, scheme: "https" as const };
    mockStorage[STORAGE_KEY] = JSON.stringify(httpsPairing);

    expect(await store.load()).toBeNull();
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      expect.anything()
    );

    mockStorage[STORAGE_KEY] = JSON.stringify({
      ...httpsPairing,
      fp: "ab".repeat(32),
    });
    expect(await store.load()).toEqual({
      ...httpsPairing,
      fp: "ab".repeat(32),
    });
  });

  it("clears pairing and deletes key", async () => {
    await store.save(validPairing);
    expect(mockStorage[STORAGE_KEY]).toBeDefined();

    await store.clear();
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      STORAGE_KEY,
      expect.anything()
    );
    expect(mockStorage[STORAGE_KEY]).toBeUndefined();
  });

  it("wraps storage failures in RemoteError without exposing token", async () => {
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValueOnce(
      new Error("Keychain hardware error")
    );

    await expect(store.save(validPairing)).rejects.toThrow(RemoteError);
    try {
      await store.save(validPairing);
    } catch (err: any) {
      expect(err.kind).toBe("SERVER");
      expect(err.message).toBe("secure storage failed");
      expect(err.message).not.toContain(validPairing.token);
    }
  });
});

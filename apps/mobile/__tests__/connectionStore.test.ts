import * as SecureStore from 'expo-secure-store';
import { ConnectionStore } from '../src/api/connectionStore';
import type { ConnectionInfo } from '../src/api/types';

jest.mock('expo-secure-store', () => {
  let store: Record<string, string> = {};
  return {
    getItemAsync: jest.fn(async (key: string) => store[key] || null),
    setItemAsync: jest.fn(async (key: string, value: string) => {
      store[key] = value;
    }),
    deleteItemAsync: jest.fn(async (key: string) => {
      delete store[key];
    }),
    __reset: () => {
      store = {};
    },
  };
});

describe('ConnectionStore', () => {
  let store: ConnectionStore;

  beforeEach(() => {
    (SecureStore as any).__reset();
    jest.clearAllMocks();
    store = new ConnectionStore();
  });

  const sampleConnection: ConnectionInfo = {
    host: '100.64.1.2',
    port: 8765,
    token: 'test_token_43_characters_urlsafe_abcdefghijk',
    deviceId: 'd_123456789',
    serverName: 'Main-Workstation',
    scope: 'mobile',
  };

  test('round-trip save, get, and clear', async () => {
    // Initially empty
    const initial = await store.getConnection();
    expect(initial).toBeNull();

    // Save
    const saveOk = await store.saveConnection(sampleConnection);
    expect(saveOk).toBe(true);

    // Retrieve
    const retrieved = await store.getConnection();
    expect(retrieved).not.toBeNull();
    expect(retrieved).toEqual(sampleConnection);

    // Clear
    const clearOk = await store.clearConnection();
    expect(clearOk).toBe(true);

    const afterClear = await store.getConnection();
    expect(afterClear).toBeNull();
  });

  test('handles corrupted storage data gracefully without crashing', async () => {
    (SecureStore.getItemAsync as jest.Mock).mockResolvedValueOnce('invalid json{');
    const result = await store.getConnection();
    expect(result).toBeNull();
  });

  test('handles incomplete schema gracefully', async () => {
    (SecureStore.getItemAsync as jest.Mock).mockResolvedValueOnce(
      JSON.stringify({ host: '127.0.0.1' })
    );
    const result = await store.getConnection();
    expect(result).toBeNull();
  });

  test('handles storage exceptions gracefully without throwing', async () => {
    (SecureStore.getItemAsync as jest.Mock).mockRejectedValueOnce(new Error('Keystore failure'));
    const result = await store.getConnection();
    expect(result).toBeNull();

    (SecureStore.setItemAsync as jest.Mock).mockRejectedValueOnce(new Error('Keystore failure'));
    const saveResult = await store.saveConnection(sampleConnection);
    expect(saveResult).toBe(false);

    (SecureStore.deleteItemAsync as jest.Mock).mockRejectedValueOnce(new Error('Keystore failure'));
    const clearResult = await store.clearConnection();
    expect(clearResult).toBe(false);
  });
});

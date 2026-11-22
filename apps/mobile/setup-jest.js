// Restore Node's native fetch if shadowed by Expo / React Native mocks in Jest
if (typeof globalThis.originalfetch === 'function') {
  globalThis.fetch = globalThis.originalfetch;
}

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock')
);

jest.mock('@react-native-community/netinfo', () =>
  require('@react-native-community/netinfo/jest/netinfo-mock.js')
);

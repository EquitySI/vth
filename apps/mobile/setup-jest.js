// Restore Node's native fetch if shadowed by Expo / React Native mocks in Jest
if (typeof globalThis.originalfetch === 'function') {
  globalThis.fetch = globalThis.originalfetch;
}

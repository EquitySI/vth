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

// Nothing moves by itself in a test: an animation is at its end as soon as it starts. Without this the slide of a sheet goes on
// after the test looked at it, on the real clock.
const { PlatformConstants } = require('react-native/Libraries/BatchedBridge/NativeModules').default;
const constants = PlatformConstants.getConstants();
PlatformConstants.getConstants = () => ({ ...constants, isDisableAnimations: true });
// And nobody waits: what stands in a window takes a tap at once. The rules of that wait unmock it (window.rules.test.tsx).
jest.mock('./src/design/primitives/moments', () => ({
  ...jest.requireActual('./src/design/primitives/moments'),
  after: (_ms, done) => {
    done();
    return () => undefined;
  },
}));

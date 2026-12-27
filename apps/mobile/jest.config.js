module.exports = {
  preset: "jest-expo",
  setupFiles: ["<rootDir>/setup-jest.js"],
  setupFilesAfterEnv: ["<rootDir>/setup-jest-loaded.js"],
  transformIgnorePatterns: [
    "node_modules/(?!((jest-)?react-native|@react-native(-community)?)|expo(nent)?|@expo(nent)?/.*|@expo-google-fonts/.*|react-navigation|@react-navigation/.*|standard-navigation|@sentry/react-native|native-base|react-native-svg)",
  ],
  // The first render of a screen can take several seconds when the machine is busy; the default
  // 5 s made chat/pickers.test.tsx fail under load (it passed when run alone).
  testTimeout: 30000,
  testMatch: ["**/__tests__/**/*.test.[jt]s?(x)"],
};

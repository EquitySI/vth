module.exports = {
  preset: "jest-expo",
  setupFiles: ["<rootDir>/setup-jest.js"],
  transformIgnorePatterns: [
    "node_modules/(?!((jest-)?react-native|@react-native(-community)?)|expo(nent)?|@expo(nent)?/.*|@expo-google-fonts/.*|react-navigation|@react-navigation/.*|standard-navigation|@sentry/react-native|native-base|react-native-svg)",
  ],
  testMatch: ["**/__tests__/**/*.test.[jt]s?(x)"],
};

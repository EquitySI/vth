const { FlatCompat } = require("@eslint/eslintrc");

const compat = new FlatCompat({
  baseDirectory: __dirname,
});

module.exports = [
  {
    ignores: [
      "node_modules/",
      "dist/",
      ".expo/",
      "coverage/",
      "eslint.config.js",
      ".eslintrc.js",
      "babel.config.js",
      "setup-jest.js",
      "setup-jest-loaded.js",
    ],
  },
  ...compat.extends("expo"),
  {
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "no-console": "error",
    },
  },
];

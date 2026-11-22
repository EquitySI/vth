module.exports = {
  extends: ["expo"],
  ignorePatterns: ["node_modules/", "dist/", ".expo/", "coverage/"],
  overrides: [
    {
      files: ["src/**/*.{ts,tsx}"],
      rules: {
        "no-console": "error",
      },
    },
  ],
};

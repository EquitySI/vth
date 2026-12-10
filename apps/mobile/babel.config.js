const path = require("path");

// The design's JSX factory (src/design/i18n/jsx-runtime.ts) draws every Text and every named prop through the catalog
// lookup, so a control shows the person's language without the screen asking. It is given as a path, because the
// jest runner and Metro both read a path the same way; tsconfig.json says the same as `@/design/i18n`.
const catalog = path.resolve(__dirname, "src/design/i18n");
const sources = [path.resolve(__dirname, "src"), path.resolve(__dirname, "app")];

module.exports = function (api) {
  api.cache(true);
  return {
    presets: ["babel-preset-expo"],
    overrides: [
      {
        include: sources,
        presets: [["babel-preset-expo", { jsxImportSource: catalog }]],
      },
    ],
  };
};

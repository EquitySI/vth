const path = require("path");

// The design's JSX factory (src/design/i18n/jsx-runtime.ts) draws every Text and every named prop through the catalog
// lookup, so a control shows the person's language without the screen asking. It is given as a path, because the
// jest runner and Metro both read a path the same way; tsconfig.json says the same as `@/design/i18n`.
const catalog = path.resolve(__dirname, "src/design/i18n");
const sources = [path.resolve(__dirname, "src"), path.resolve(__dirname, "app")];

// The files the factory applies to, as a function and not as the paths themselves. Babel refuses a path in `include`
// when it loads the config without a file, and Metro does that once to key its cache ("Configuration contains
// string/RegExp pattern, but no filename was passed to Babel"); a function is called with no file and says no. For a
// file the answer is the path's: the file lies under one of the folders.
const underSources = (filename) => typeof filename === "string" && sources.some((dir) => filename.startsWith(dir + path.sep));

module.exports = function (api) {
  api.cache(true);
  return {
    presets: ["babel-preset-expo"],
    overrides: [
      {
        include: underSources,
        presets: [["babel-preset-expo", { jsxImportSource: catalog }]],
      },
    ],
  };
};

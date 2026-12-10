import * as path from "path";

// babel.config.js read the way Metro reads it. Metro keys its transform cache by loading the config once with no file
// (`getCacheKey` of @expo/metro-config); a path in the config's `include` made that fail with "Configuration contains
// string/RegExp pattern, but no filename was passed to Babel", and the app could not be bundled. jest always passes a
// file, so it never saw the error; these tests pass none.

// eslint-disable-next-line @typescript-eslint/no-require-imports
const babel = require("@babel/core") as typeof import("@babel/core");
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { getCacheKey } = require("@expo/metro-config/build/babel-transformer") as { getCacheKey: (options: { projectRoot: string }) => string };

const ROOT = path.resolve(__dirname, "../..");
const CONFIG = path.join(ROOT, "babel.config.js");
const CALLER = { name: "metro", platform: "android" } as const;

describe("babel.config.js", () => {
  it("loads with no file, as Metro loads it to key its cache", () => {
    expect(() => babel.loadPartialConfig({ cwd: ROOT, root: ROOT, configFile: CONFIG, babelrc: false, caller: CALLER })).not.toThrow();
  });

  it("is read by Metro's own cache key", () => {
    expect(() => getCacheKey({ projectRoot: ROOT })).not.toThrow();
  });

  it("loads with a file of the app", () => {
    const config = babel.loadPartialConfig({ cwd: ROOT, root: ROOT, configFile: CONFIG, babelrc: false, filename: path.join(ROOT, "src/screens/Page.tsx"), caller: CALLER });
    expect(config).not.toBeNull();
  });

  const compile = (file: string) => {
    const result = babel.transformSync("export const page = <Text>Hello</Text>;", {
      cwd: ROOT,
      root: ROOT,
      configFile: CONFIG,
      babelrc: false,
      filename: path.join(ROOT, file),
      caller: CALLER,
      sourceType: "module",
    });
    return result?.code ?? "";
  };

  it.each(["src/screens/Page.tsx", "app/(tabs)/page.tsx"])("draws the JSX of %s through the design's factory", (file) => {
    expect(compile(file)).toContain("design/i18n/jsx-runtime");
  });

  it.each(["node_modules/some-package/Page.tsx", "scripts/Page.tsx", "src-other/Page.tsx"])("leaves the JSX of %s to React", (file) => {
    const code = compile(file);
    expect(code).toContain("react/jsx-runtime");
    expect(code).not.toContain("design/i18n/jsx-runtime");
  });
});

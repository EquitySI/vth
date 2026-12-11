import { readdirSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import ts from "typescript";

// Every source file of the app is reached from a route (Spec 30 section 6.8, NEXT-55): one TypeScript program is built
// from every route file under app/, following static imports, dynamic imports and the JSX runtime of src/design/i18n,
// and a file under src/ that the program does not hold is dead code. Delete it with its own test. A file used at run
// time in a way TypeScript cannot see is listed below with the reason, never deleted.

const root = resolve(__dirname, "..", "..");
const app = join(root, "app");
const src = join(root, "src");

/** Files that stay although the program does not reach them, each with the reason. Keys are paths below `apps/mobile/src/`. */
const KEPT: Record<string, string> = {
  "design/primitives/testing.ts": "test helper: the tests of the primitives import it; the app never does",
  "design/i18n/jsx-dev-runtime.ts": "the development JSX runtime: babel-preset-expo loads `@/design/i18n/jsx-dev-runtime` by name (jsxImportSource in babel.config.js), which no import shows",
};

const isTestFile = (file: string) => /\.test\.tsx?$/.test(file) || file.split(sep).includes("__tests__");
const isSource = (file: string) => /\.tsx?$/.test(file) && !file.endsWith(".d.ts") && !isTestFile(file);

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((item) => {
    const path = join(dir, item.name);
    return item.isDirectory() ? walk(path) : [path];
  });
}

function reached(): Set<string> {
  const config = ts.readConfigFile(join(root, "tsconfig.json"), ts.sys.readFile);
  const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, root);
  const routes = walk(app).filter(isSource);
  const program = ts.createProgram({ rootNames: routes, options: { ...parsed.options, noEmit: true } });
  return new Set(program.getSourceFiles().map((file) => resolve(file.fileName)));
}

const below = (file: string) => relative(src, file).split(sep).join("/");

describe("the app's source files", () => {
  const held = reached();
  const files = walk(src).filter(isSource);

  it("the program starts from the routes and holds the app", () => {
    expect(held.has(join(app, "_layout.tsx"))).toBe(true);
    expect(held.size).toBeGreaterThan(100);
  });

  it("every source file under src/ is reached from a route, or is listed with the reason it stays", () => {
    const unreached = files.filter((file) => !held.has(file) && !(below(file) in KEPT)).map(below);
    // The message names the way out: delete the file with its tests, or list it in KEPT with the reason.
    expect(unreached).toEqual([]);
  });

  it("lists only files that exist and that the program does not reach", () => {
    const names = new Set(files.map(below));
    for (const name of Object.keys(KEPT)) {
      expect(names.has(name)).toBe(true);
      expect(held.has(join(src, name))).toBe(false);
    }
  });
});

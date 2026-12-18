import { readdirSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { describe, expect, it } from "vitest";

// Every source file of the web app is reached from the entry (Spec 16 section 19, NEXT-55): one TypeScript program is
// built from src/main.tsx, following static imports, dynamic imports and the JSX runtime of src/i18n, and a file under
// src/ that the program does not hold is dead code. Delete it with its own test. A file used at run time in a way
// TypeScript cannot see is listed below with the reason, never deleted.

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(web, "src");
const entry = join(src, "main.tsx");

const PAPER = "the Paper screen: /paper redirects to /research/alphas (plan decision 3) and the screen stays for the research lists that fold the paper session in (tests/paper.test.tsx draws it)";

/** Files that stay although the program does not reach them, each with the reason. Keys are paths below `web/src/`. */
const KEPT: Record<string, string> = {
  "design/primitives/testing.ts": "test helper: the tests of the primitives, the dock and the chat import it; the app never does",
  "screens/plugins/testing.ts": "test helper: the catalog, the offers and the fake API the tests of the Plugins screens share; the app never imports it",
  "design/tokens/css.ts": "test oracle: tokensCss() is the token sheet that tokens.test.ts and design-kit.test.tsx check the stylesheets against",
  "i18n/terms.ts": "test data: the quant and trading words that the completeness tests of every screen leave in English",
  "plugins/view/specimens.ts": "test data: the view specimens and leak trees the renderer tests and the worker e2e harness share; the app never imports it",
  "design/contract/alphaPage.ts": "design contract copied with the design system (UX-08c): UX-08h (the alpha page) builds the screen that reads it",
  "design/contract/alphaSetup.ts": "design contract copied with the design system (UX-08c): UX-08h (the Setup tab) builds the screen that reads it",
  "design/contract/brokerRead.ts": "design contract copied with the design system (UX-08c): UX-08m (the plugin host API) builds the screen that reads it",
  "design/contract/communityChange.ts": "design contract copied with the design system (UX-08c): UX-08m (the plugin catalog) builds the screen that reads it",
  "design/contract/communityList.ts": "design contract copied with the design system (UX-08c): UX-08m (the plugin catalog) builds the screen that reads it",
  "design/contract/connectorVenues.ts": "design contract copied with the design system (UX-08c): UX-08f (the venues) builds the screen that reads it",
  "design/contract/dnseData.ts": "design contract copied with the design system (UX-08c): UX-08m (the plugin host API) builds the screen that reads it",
  "design/contract/downloads.ts": "design contract copied with the design system (UX-08c): UX-08f (Download data) builds the screen that reads it",
  "design/contract/liveHome.ts": "design contract copied with the design system (UX-08c): UX-08f (the Live summary) builds the screen that reads it",
  "design/contract/orderIntent.ts": "design contract copied with the design system (UX-08c): UX-08m (a design sketch held for the owner) builds the screen that reads it",
  "design/contract/pluginData.ts": "design contract copied with the design system (UX-08c): UX-08m (the plugin host API) builds the screen that reads it",
  "design/contract/pluginIds.ts": "design contract copied with the design system (UX-08c): UX-08m (plugin ids) builds the screen that reads it",
  "design/contract/runSlot.ts": "design contract copied with the design system (UX-08c): UX-08l (the Run slot) builds the screen that reads it",
  "design/contract/viewTree.ts": "design contract copied with the design system (UX-08c): UX-08m (the worker plugin view) builds the screen that reads it",
  "components/paper/DriftCard.tsx": PAPER,
  "design/contract/paper.ts": PAPER,
  "pages/Paper.tsx": PAPER,
  "screens/paper/Paper.tsx": PAPER,
  "screens/paper/PaperSessionView.tsx": PAPER,
  "screens/paper/client.ts": PAPER,
  "screens/paper/format.ts": PAPER,
  "screens/paper/screen.ts": PAPER,
  "i18n/jsx-dev-runtime.ts": "the development JSX runtime: Vite and Vitest load `@lang/jsx-dev-runtime` by name (jsxImportSource in vite.config.ts), which no import shows",
};

const isTest = (file: string) => /\.test\.tsx?$/.test(file);
const isSource = (file: string) => /\.tsx?$/.test(file) && !file.endsWith(".d.ts") && !isTest(file);

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((item) => {
    const path = join(dir, item.name);
    return item.isDirectory() ? walk(path) : [path];
  });
}

function reached(): Set<string> {
  const config = ts.readConfigFile(join(web, "tsconfig.json"), ts.sys.readFile);
  const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, web);
  const program = ts.createProgram({ rootNames: [entry], options: { ...parsed.options, noEmit: true } });
  return new Set(program.getSourceFiles().map((file) => resolve(file.fileName)));
}

const below = (file: string) => relative(src, file).split(sep).join("/");

describe("the web app's source files", () => {
  const held = reached();
  const files = walk(src).filter(isSource);

  it("the program starts from the entry and holds the app", () => {
    expect(held.has(entry)).toBe(true);
    expect(held.size).toBeGreaterThan(100);
  });

  it("every source file under src/ is reached from src/main.tsx, or is listed with the reason it stays", () => {
    const unreached = files.filter((file) => !held.has(file) && !(below(file) in KEPT)).map(below);
    expect(unreached, "unreached files: delete them with their tests, or list them in KEPT with the reason").toEqual([]);
  });

  it("lists only files that exist and that the program does not reach", () => {
    const names = new Set(files.map(below));
    for (const name of Object.keys(KEPT)) {
      expect(names.has(name), `${name} is listed in KEPT but does not exist`).toBe(true);
      expect(held.has(join(src, name)), `${name} is reached: take it out of KEPT`).toBe(false);
    }
  });
});

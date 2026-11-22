// Loader for the Node E2E runner (Spec 30 section 8.3).
//
// The runner imports the app's own TypeScript modules from `src/api`, which are written for Metro:
// imports have no file extension and `http.ts` imports `expo/fetch`. Node cannot load that as is.
// This hook (registered with `node --import`) does exactly two things:
//   1. maps `expo/fetch` to `expo-fetch.mjs`, a shim over the global fetch;
//   2. resolves extensionless relative imports and transforms `.ts`/`.tsx` files with Babel's
//      TypeScript preset. The app's tsconfig and Babel config stay untouched.
import { existsSync, readFileSync, statSync } from "node:fs";
import { registerHooks } from "node:module";
import { dirname, resolve as resolvePath } from "node:path";
import { URL, fileURLToPath, pathToFileURL } from "node:url";

import babel from "@babel/core";
import presetTypeScript from "@babel/preset-typescript";

const SHIM_URL = new URL("./expo-fetch.mjs", import.meta.url).href;

function isFile(path) {
  return existsSync(path) && statSync(path).isFile();
}

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "expo/fetch") {
      return { url: SHIM_URL, shortCircuit: true };
    }

    const isRelative = specifier.startsWith("./") || specifier.startsWith("../");
    if (isRelative && context.parentURL && context.parentURL.startsWith("file:")) {
      const base = resolvePath(dirname(fileURLToPath(context.parentURL)), specifier);
      for (const candidate of [
        base,
        `${base}.ts`,
        `${base}.tsx`,
        `${base}.js`,
        `${base}/index.ts`,
      ]) {
        if (isFile(candidate)) {
          return { url: pathToFileURL(candidate).href, shortCircuit: true };
        }
      }
    }

    return nextResolve(specifier, context);
  },

  load(url, context, nextLoad) {
    if (url.endsWith(".ts") || url.endsWith(".tsx")) {
      const filename = fileURLToPath(url);
      const result = babel.transformSync(readFileSync(filename, "utf8"), {
        filename,
        babelrc: false,
        configFile: false,
        sourceMaps: "inline",
        presets: [[presetTypeScript, { isTSX: url.endsWith(".tsx") }]],
      });
      return { format: "module", source: result?.code ?? "", shortCircuit: true };
    }
    return nextLoad(url, context);
  },
});

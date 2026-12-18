// What the "Create a plugin" panel says (UX-07e): the template layout, the commands and the rules, as data, so the panel
// draws them and a test reads them. The layout and the build output are those of the community repository's
// `_template/plugin-vite` (its README): `dist/` holds index.html, main.js, style.css and vth-plugin.json, and the install
// names the plugin by its id `<owner>/<name>` (a bare name is read as `equitysi/<name>`). A `create` command and
// publishing to the community catalog do not exist: the panel marks them "Not available yet".

/** The layout of the template project, one line each, as the panel prints it. */
export const TEMPLATE_TREE: readonly string[] = [
  "my-plugin/",
  "  vth-plugin.json   manifest: schema, name, title, version, entry index.html, runtime iframe, icon, host_api, permissions, connect, sends",
  "  package.json      scripts: dev, build, test",
  "  vite.config.ts    the build: base ./, one chunk, a classic script, CSS assets as data: URLs",
  "  tsconfig.json",
  "  index.html",
  "  src/",
  "    main.tsx",
  "    App.tsx",
  "    style.css",
  "    vth.d.ts        types of the vth object: hello, market.*, ui.*",
  "  tests/",
  "  dist/             what the build writes and vth installs",
  "    index.html",
  "    main.js",
  "    style.css",
  "    vth-plugin.json",
  "  README.md",
];

export const TEMPLATE_TEXT: string = TEMPLATE_TREE.join("\n");

export interface PluginCommand {
  id: string;
  /** What it does, read before the command. */
  label: string;
  command: string;
}

/** The three commands that work today: run it, build it, install the build on this PC. */
export const PLUGIN_COMMANDS: readonly PluginCommand[] = [
  { id: "dev", label: "Run it while you write it", command: "npm run dev" },
  { id: "build", label: "Build the dist folder", command: "npm run build" },
  { id: "install", label: "Install the build on this PC", command: "vth plugins js-install your-name/my-plugin --path dist" },
];

export interface PluginRule {
  id: string;
  text: string;
  detail: string;
}

/** The checks the plugin checker makes, as a checklist a person goes through before installing. */
export const PLUGIN_RULES: readonly PluginRule[] = [
  { id: "entry", text: "One HTML entry", detail: "index.html loads one script (main.js) and one style sheet (style.css) by relative path. The host puts them into one document in a sandboxed iframe." },
  { id: "import", text: "No dynamic import", detail: "A plugin loads no module at run time: build with one chunk." },
  { id: "css", text: "CSS assets are data URLs", detail: "A font or an image used by a style is written into the file, not linked." },
  { id: "types", text: "Allowed file types only", detail: "Only .html .js .css .json .svg .png .woff2 and .txt files. The checker names any other file it finds." },
  { id: "size", text: "5 MB in all", detail: "The whole folder is at most 5 MB." },
  { id: "network", text: "Network only to the hosts in connect", detail: "A request to a host the manifest does not list is stopped, and the plugin page says so." },
  { id: "worker", text: "A worker plugin has no page", detail: "A worker runs with no DOM, so React cannot draw there: use runtime iframe for anything that shows." },
];

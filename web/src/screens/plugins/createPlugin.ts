import { PLUGIN_KINDS, type PluginKind } from "../../api/plugins";

// What the "Create a plugin" panel says (UX-07e): the kinds with what the template of each holds and the two commands
// that start one, and for a page the layout of a Vite project, its commands and the rules, as data, so the panel draws them
// and a test reads them. The templates are those of the community repository, `_template/<kind>/`: `make new` at the root of a
// copy of it writes `<kind>/<login>/<name>/`. The layout and the build output are those of the community repository's
// `_template/plugin-vite` (its README): `dist/` holds index.html, main.js, style.css and vth-plugin.json, and the install
// names the plugin by its id `<owner>/<name>` (a bare name is read as `equitysi/<name>`). A `vth` command that creates a
// plugin, a `create` command of npm and publishing from this page do not exist: the panel marks them "Not available yet".

/** The kinds in two groups: what is Python code and what is not. */
export const KIND_GROUPS: readonly { label: string; kinds: readonly PluginKind[] }[] = [
  { label: "No Python code", kinds: ["profile", "execution-profile", "page"] },
  { label: "Python code", kinds: ["connector", "dataset", "execution", "harness"] },
];

/** What the template of each kind holds, one line each. */
export const TEMPLATE_HOLDS: Readonly<Record<PluginKind, string>> = {
  profile: "One file, profile.yaml: the market, what it trades (spot, stock or future), its hours, lot, tick size and fees.",
  connector: "A Python package for one venue: orders, balances, positions and fills, with the contract test.",
  dataset: "A Python package that downloads bars from one source, with a test on a saved answer. A recipe needs no code.",
  execution: "A Python package with one algorithm that splits a parent order into child orders, with its test.",
  "execution-profile": "One file, execution-profile.yaml: how an order is worked, with its algorithm, timing, price, sizes and the age of the data.",
  harness: "A Python package that starts one agent program and reads its answers, so Chat can offer it, with a test on saved answers.",
  page: "A web page in its own tab: index.html, main.js, style.css and vth-plugin.json, with a test.",
};

export const isKind = (value: string): value is PluginKind => PLUGIN_KINDS.some((kind) => kind === value);

/** The commands of a copy of the community repository: write the plugin from its template, then check it. */
export const templateCommands = (kind: PluginKind): readonly PluginCommand[] => [
  { id: "new", label: "Copy the template to your own folder", command: `make new TYPE=${kind} OWNER=your-login SLUG=my-${kind}` },
  { id: "check", label: "Check it before you share it", command: `make check TYPE=${kind} ENTRY=${kind}/your-login/my-${kind}` },
];

/** The layout of the Vite project of a page, one line each, as the panel prints it. */
export const TEMPLATE_TREE: readonly string[] = [
  "my-page/",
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

/** The three commands of a page that work today: run it, build it, install the build on this PC. */
export const PLUGIN_COMMANDS: readonly PluginCommand[] = [
  { id: "dev", label: "Run it while you write it", command: "npm run dev" },
  { id: "build", label: "Build the dist folder", command: "npm run build" },
  { id: "install", label: "Install the build on this PC", command: "vth plugins js-install your-login/my-page --path dist" },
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
  { id: "worker", text: "A worker has no document", detail: "A worker runs with no DOM, so React cannot draw there: use runtime iframe for anything that shows." },
];

// What the "Create a plugin" panel says (UX-07e): the template layout, the commands and the rules, as data, so the panel
// draws them and a test reads them. The template, its `vth.d.ts` and publishing to the community catalog are future
// repository work: the panel marks each "Not available yet" and never offers them as a way that works today.

/** The layout of the template project, one line each, as the panel prints it. */
export const TEMPLATE_TREE: readonly string[] = [
  "my-plugin/",
  "  vth-plugin.json   manifest: schema, name, title, version, entry index.html, runtime iframe, icon, host_api, permissions, connect, sends",
  "  package.json      scripts: dev, build, test",
  "  vite.config.ts    single-file build, base ./, one chunk",
  "  tsconfig.json",
  "  index.html",
  "  src/",
  "    main.tsx",
  "    App.tsx",
  "    style.css",
  "    vth.d.ts        types of the vth object: hello, market.*, ui.*",
  "  tests/",
  "  dist/",
  "    index.html      what the build writes and vth installs",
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
  { id: "build", label: "Build one HTML file", command: "npm run build" },
  { id: "install", label: "Install the build on this PC", command: "vth plugins js-install my-plugin --path dist" },
];

export interface PluginRule {
  id: string;
  text: string;
  detail: string;
}

/** The checks the plugin checker makes, as a checklist a person goes through before installing. */
export const PLUGIN_RULES: readonly PluginRule[] = [
  { id: "entry", text: "One HTML entry", detail: "The build is one index.html with its script and styles inlined. It runs in one sandboxed iframe." },
  { id: "import", text: "No dynamic import", detail: "A plugin loads no module at run time: build with one chunk." },
  { id: "css", text: "CSS assets are data URLs", detail: "A font or an image used by a style is written into the file, not linked." },
  { id: "types", text: "Allowed file types only", detail: "Only .html .js .css .json .svg .png .woff2 and .txt files. The checker names any other file it finds." },
  { id: "size", text: "5 MB in all", detail: "The whole folder is at most 5 MB." },
  { id: "network", text: "Network only to the hosts in connect", detail: "A request to a host the manifest does not list is stopped, and the plugin page says so." },
  { id: "worker", text: "A worker plugin has no page", detail: "A worker runs with no DOM, so React cannot draw there: use runtime iframe for anything that shows." },
];

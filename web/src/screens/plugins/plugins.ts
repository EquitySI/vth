import { checkCli, checkName } from "../../api/plugins";
import type { PluginItem, PluginKind, PluginSource, PluginsView } from "../../design/contract/plugins";

// What the Plugins screen does with its data (Spec 16 section 18.26, Spec 37): the words, the commands a
// person copies into a terminal (a row never has an Install button, D-101), what a refresh changed, and the
// small reducer of what is open. Pure functions.

/** The text of Spec 37 section 11, shown after a refresh finds a change. */
export const RESTART_TEXT = "Restart vth serve, the desktop app and any paper, live or exec run to load the change.";

export const KIND_TITLE: Record<PluginKind, string> = {
  connectors: "Connectors",
  execution: "Execution algorithms",
};

/** What each package adds, in a line. */
export const KIND_ADDS: Record<PluginKind, string> = {
  connectors: "The live halves of the venue connectors: the code that talks to a real account.",
  execution: "Algorithms that slice a parent order into child orders in an exec run.",
};

/** The noun for what `provides` lists. */
export const PROVIDES_LABEL: Record<PluginKind, string> = {
  connectors: "Live connectors",
  execution: "Algorithms",
};

export function isEmptyPlugins(view: PluginsView): boolean {
  return view.items.every((item) => !item.installed);
}

export function counts(view: PluginsView): { installed: number; broken: number } {
  return {
    installed: view.items.filter((item) => item.installed).length,
    broken: view.items.filter((item) => item.status === "broken").length,
  };
}

/** The first seven characters of a commit, as git shows them. */
export function shortCommit(commit: string): string {
  return commit.slice(0, 7);
}

/** Where a package came from, in words. */
export function sourceText(source: PluginSource, installed: boolean): string {
  if (source === null) {
    return installed ? "A package index, or installed by hand" : "-";
  }
  switch (source.kind) {
    case "git":
      return `${source.url} at ${shortCommit(source.commit)}`;
    case "folder":
      return `${source.editable ? "Editable folder" : "Folder"} ${source.path}`;
    case "other":
      return source.url;
  }
}

/** A connector key "binance:LIVE" as words ("binance, live"); an algorithm name stays as it is. */
export function providedLabel(kind: PluginKind, key: string): string {
  if (kind !== "connectors") {
    return key;
  }
  const [id = key, environment = ""] = key.split(":");
  return environment ? `${id}, ${environment.toLowerCase()}` : id;
}

export interface PluginCommand {
  id: string;
  /** What the command does, above it. */
  label: string;
  command: string;
  /** A line under it: what to change, or why a command is missing. */
  note?: string | undefined;
}

/** A value the person fills in a command they copy. */
const slot = (name: string) => `<${name}>`;

/** The commands a person may run for one row (Spec 37 sections 4 and 5), as text to copy. Nothing the server said goes
 * into a command before it passes the rule of `api/plugins.ts` (the program is `vth` or an absolute path ending in
 * `/vth` with no character a shell reads inside quotes, the name is a catalog name): a value that fails gets no
 * command, so a copied line never holds more than it shows. The program and the name are single-quoted. */
export function commandsOf(item: PluginItem, view: PluginsView): PluginCommand[] {
  if (view.changes === "none") {
    return [];
  }
  if (!checkName(item.name)) {
    return [];
  }
  const name = `'${item.name}'`;
  if (view.changes === "by_hand") {
    const requirement = `${item.name} @ git+${slot("git-url")}@${slot("commit")}^0`;
    const program = checkCli(view.cli);
    return [
      {
        id: "pip-install",
        label: item.installed ? "Install it again with pip" : "Install with pip",
        command: `python -m pip install --no-deps "${requirement}"`,
        note: "Windows changes plugins by hand. Then run the check below.",
      },
      ...(item.installed
        ? [{ id: "pip-remove", label: "Remove with pip", command: `python -m pip uninstall -y ${name}` }]
        : []),
      ...(program === null ? [] : [{ id: "list", label: "Check what loads", command: `'${program}' plugins list` }]),
    ];
  }
  const program = checkCli(view.cli);
  if (program === null) {
    return [];
  }
  const cli = `'${program}'`;
  const fromGit: PluginCommand = {
    id: "install-url",
    label: "Install from a git repository",
    command: `${cli} plugins install ${name} --url ${slot("git-url")}`,
    note: "Add --commit <40-character hash> to pin a commit; without it the newest commit is used and shown first.",
  };
  const fromFolder: PluginCommand = {
    id: "install-path",
    label: "Install from a folder",
    command: `${cli} plugins install ${name} --path ${slot("folder")}`,
  };
  if (!item.installed) {
    return [fromGit, fromFolder];
  }
  const remove: PluginCommand = { id: "remove", label: "Remove it", command: `${cli} plugins remove ${name}` };
  if (item.status === "broken") {
    return [fromGit, remove];
  }
  const source = item.source;
  if (source === null || source.kind === "other") {
    return [
      {
        ...fromGit,
        note: "It was installed by hand or from a package index, so it has no update: install it again from a source.",
      },
      remove,
    ];
  }
  if (source.kind === "folder" && source.editable) {
    return [
      {
        ...remove,
        note: `It is installed in editable mode from ${source.path}: its changes apply after a restart, so there is nothing to update.`,
      },
    ];
  }
  return [
    {
      id: "update",
      label: "Update it",
      command: `${cli} plugins update ${name}`,
      note: source.kind === "git" ? "Fetches the newest commit of the same repository." : "Builds the folder again.",
    },
    remove,
  ];
}

/** True when the program of the copied commands is refused: the page says so in place of the commands. */
export function cliRefused(view: PluginsView): boolean {
  return view.changes === "terminal" && checkCli(view.cli) === null;
}

/** True when no `vth` was found next to this Python, so the commands start with the `vth` of the PATH. */
export function cliFallback(view: PluginsView): boolean {
  return view.changes === "terminal" && view.cli === "vth";
}

/** Spec 37 section 4: what installing a package does, said before any command. */
export const TRUST_TEXT =
  "Installing a package runs its code with your rights, and that code places orders (connectors) or chooses child orders (execution). Install only a source you reviewed, pinned to a commit you reviewed. A host can serve a commit that is on no branch or tag of the repository, so the URL does not prove that a typed commit belongs to it.";

/** What a refresh compares to know that a package was installed, changed or removed in a terminal. */
export function fingerprintOf(view: PluginsView): string {
  return view.items
    .map((item) => {
      const where = item.source === null ? "-" : item.source.kind === "git" ? item.source.commit : item.source.kind;
      return `${item.name}:${item.installed ? item.version : "none"}:${where}:${item.status}`;
    })
    .join("|");
}

// ---- what is open ----

export interface PluginsUi {
  /** The fingerprint of the first read; null until one arrives. */
  baseline: string | null;
  /** A refresh found a change: say that a restart loads it. */
  restart: boolean;
  /** The id ("<package>:<command>") of the command copied last. */
  copied: string | null;
}

export type PluginsAction =
  | { type: "read"; fingerprint: string }
  | { type: "copied"; id: string }
  | { type: "dismiss-restart" };

export const initialPluginsUi: PluginsUi = { baseline: null, restart: false, copied: null };

export function pluginsUi(ui: PluginsUi, action: PluginsAction): PluginsUi {
  switch (action.type) {
    case "read":
      if (ui.baseline === null) {
        return { ...ui, baseline: action.fingerprint };
      }
      return action.fingerprint === ui.baseline
        ? ui
        : { ...ui, baseline: action.fingerprint, restart: true, copied: null };
    case "copied":
      return { ...ui, copied: action.id };
    case "dismiss-restart":
      return { ...ui, restart: false };
  }
}

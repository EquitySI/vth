import type { IconName } from "../../design/primitives";
import { availabilityOf, availabilityText, providerRows, type HarnessRow } from "./providers";

// The `/` menu of the composer (UX-08j, design chat-composer): the seven commands of THE APP, not of the harness. The app
// passes a prompt to the harness unchanged and does not know whether the harness reads slash commands of its own, so a
// word that is not one of these goes to the harness as text (the menu says so). Everything here is a function of the
// draft: "/" lists the commands, "/har" filters them, "/harness " lists the harnesses with ready / needs login / not
// available, and running a command is picking one row.

export type SlashName = "skills" | "harness" | "new" | "model" | "effort" | "clear" | "help";

export interface SlashCommand {
  name: SlashName;
  icon: IconName;
  /** One line for the list. */
  short: string;
  /** The whole sentence, shown for the highlighted row. */
  help: string;
  /** What follows the name, if anything: `[harness]`. */
  arg: string | null;
}

export const SLASH_COMMANDS: readonly SlashCommand[] = [
  { name: "skills", icon: "puzzle", short: "Skills of this agent", help: "Open the skills of this agent. The harness is not asked.", arg: null },
  { name: "harness", icon: "bot", short: "Switch the harness", help: "Switch the harness this chat answers with. One that is not ready cannot be picked.", arg: "[harness]" },
  { name: "new", icon: "plus", short: "New session", help: "Start a new session with this agent and the harness of this chat.", arg: null },
  { name: "model", icon: "sliders", short: "Switch the model", help: "Change the model of the harness of this chat.", arg: "[model]" },
  { name: "effort", icon: "zap", short: "Set the effort", help: "Change how much the model thinks before it answers.", arg: "[effort]" },
  { name: "clear", icon: "close", short: "Clear the view", help: "Clear this chat's view. The history is kept: the rows are only hidden here.", arg: null },
  { name: "help", icon: "info", short: "List the commands", help: "List the app commands. Any other text goes to the harness as it is.", arg: null },
];

export const SLASH_HEADER = "App commands";
export const SLASH_UNKNOWN = "Not an app command: it will be sent to the harness as text";

export interface SlashItem {
  id: string;
  label: string;
  detail: string | undefined;
  icon: IconName;
  /** The harness whose coloured badge the row shows. */
  badge: string | undefined;
  help: string | undefined;
  usage: string | undefined;
  disabled: boolean;
}

export interface SlashMenu {
  kind: "commands" | "args" | "unknown";
  header: string;
  /** The name of the list for a screen reader. */
  label: string;
  items: SlashItem[];
  empty: string;
}

/** What the menu reads besides the draft: the harness rows and what this chat answers with now. */
export interface SlashContext {
  rows: readonly HarnessRow[];
  /** The harness, model and effort of the next message; "default" and "" leave the choice to the harness. */
  harness: string;
  model: string;
  effort: string;
  /** The models of that harness ("default" first) and the efforts of that model. */
  models: readonly string[];
  efforts: readonly string[];
  /** The chat is an agent's, so "/skills" has a page to open. */
  hasAgent: boolean;
}

const LINE = /^\/([a-z-]*)(?:\s(.*))?$/;

/** The command word and what follows it, when the draft starts with `/` and is one line. */
export function slashParts(draft: string): { word: string; arg: string | null } | null {
  const found = LINE.exec(draft);
  return found ? { word: found[1] ?? "", arg: found[2] ?? null } : null;
}

const item = (id: string, label: string, icon: IconName, more: Partial<Omit<SlashItem, "id" | "label" | "icon">> = {}): SlashItem => ({
  id,
  label,
  icon,
  detail: more.detail,
  badge: more.badge,
  help: more.help,
  usage: more.usage,
  disabled: more.disabled ?? false,
});

function commandItem(command: SlashCommand, ctx: SlashContext): SlashItem {
  const off = command.name === "skills" && !ctx.hasAgent;
  return item(`cmd:${command.name}`, `/${command.name}`, command.icon, {
    detail: off ? "Needs an agent's chat" : command.short,
    help: command.help,
    usage: command.arg ? `/${command.name} ${command.arg}` : `/${command.name}`,
    disabled: off,
  });
}

/** One row a harness: its badge, its name and Current, Ready, Needs login or Not available. */
function harnessItems(ctx: SlashContext): SlashItem[] {
  return providerRows(ctx.rows).map((row) => {
    const here = row.name === ctx.harness;
    const detail = here ? "Current" : availabilityText(row);
    return item(`arg:harness:${row.name}`, row.display_name || row.name, "bot", { badge: row.provider_id ?? row.name, detail, disabled: here || availabilityOf(row) !== "ready" });
  });
}

function argItems(name: SlashName, ctx: SlashContext): SlashItem[] {
  if (name === "harness") {
    return harnessItems(ctx);
  }
  if (name === "model") {
    const row = ctx.rows.find((entry) => entry.name === ctx.harness);
    const named = new Map((row?.models ?? []).map((model) => [model.id, model.name]));
    return ctx.models.map((model) => {
      const label = model === "default" ? "Default" : (named.get(model) ?? model);
      return item(`arg:model:${model}`, label, "sliders", { detail: model === ctx.model ? "Current" : model === "default" ? "The harness picks" : model, disabled: model === ctx.model });
    });
  }
  if (name === "effort") {
    return ["", ...ctx.efforts].map((level) =>
      item(`arg:effort:${level === "" ? "default" : level}`, level === "" ? "Default" : level, "zap", {
        detail: level === ctx.effort ? "Current" : level === "" ? "The harness's own" : undefined,
        disabled: level === ctx.effort,
      }),
    );
  }
  return [];
}

/** What the `/` menu shows for the draft; null when the draft is not a command being typed. */
export function slashMenu(draft: string, ctx: SlashContext): SlashMenu | null {
  const parts = slashParts(draft);
  if (!parts) {
    return null;
  }
  const unknown: SlashMenu = { kind: "unknown", header: SLASH_HEADER, label: "App commands", items: [], empty: SLASH_UNKNOWN };
  const exact = SLASH_COMMANDS.find((command) => command.name === parts.word);
  if (parts.arg !== null) {
    if (!exact) {
      return unknown;
    }
    if (exact.arg === null) {
      return { kind: "commands", header: SLASH_HEADER, label: "App commands", items: [commandItem(exact, ctx)], empty: SLASH_UNKNOWN };
    }
    const words = parts.arg.trim().toLowerCase();
    const items = argItems(exact.name, ctx).filter((entry) => words === "" || entry.label.toLowerCase().includes(words) || entry.id.toLowerCase().endsWith(words));
    return { kind: "args", header: `/${exact.name}: ${exact.short}`, label: `/${exact.name}`, items, empty: `Nothing matches "${parts.arg.trim()}"` };
  }
  const items = SLASH_COMMANDS.filter((command) => command.name.startsWith(parts.word)).map((command) => commandItem(command, ctx));
  return items.length === 0 ? unknown : { kind: "commands", header: SLASH_HEADER, label: "App commands", items, empty: SLASH_UNKNOWN };
}

/** The help text: every command on one line. */
export function helpText(): string {
  return `App commands: ${SLASH_COMMANDS.map((command) => `/${command.name}${command.arg ? ` ${command.arg}` : ""}`).join(", ")}. Any other text goes to the harness as it is.`;
}

/** The draft a row fills in on Tab: `/harness ` for a command that takes an argument, `/clear` for one that does not. */
export function completionOf(id: string): string | null {
  const parts = id.split(":");
  if (parts[0] === "cmd") {
    const command = SLASH_COMMANDS.find((entry) => entry.name === parts[1]);
    return command ? (command.arg ? `/${command.name} ` : `/${command.name}`) : null;
  }
  return parts[0] === "arg" && parts[1] ? `/${parts[1]} ${parts.slice(2).join(":")}` : null;
}

/** What picking a row asks for: fill the draft (a command that takes an argument), or run a command with its argument. */
export type SlashPick = { type: "draft"; draft: string } | { type: "run"; name: SlashName; arg: string };

export function pickOf(id: string): SlashPick | null {
  const parts = id.split(":");
  const command = SLASH_COMMANDS.find((entry) => entry.name === parts[1]);
  if (!command) {
    return null;
  }
  if (parts[0] === "cmd") {
    return command.arg ? { type: "draft", draft: `/${command.name} ` } : { type: "run", name: command.name, arg: "" };
  }
  if (parts[0] !== "arg") {
    return null;
  }
  const arg = parts.slice(2).join(":");
  // The effort row "Default" is the harness's own level, sent as nothing.
  return { type: "run", name: command.name, arg: command.name === "effort" && arg === "default" ? "" : arg };
}

/** "/harness codex": the line of a command as its row shows it. */
export const lineOf = (name: SlashName, arg: string): string => (arg === "" ? `/${name}` : `/${name} ${arg}`);

/** A harness starts a conversation of its own (Spec 26 section 9.2.2): where it did not write the last turn of a chat
 * (`harnessSwitched`), the row says that it does not see the earlier messages. */
export const switchedText = (name: string, isNew: boolean): string =>
  isNew ? `Harness switched to ${name}. It does not see the earlier messages of this chat.` : `Harness switched to ${name}`;

/** What the row of a command says it did: "Model switched to opus". */
export function ranText(name: SlashName, arg: string, author: string): string {
  switch (name) {
    case "harness":
      return `Harness switched to ${arg}`;
    case "model":
      return `Model switched to ${arg === "default" ? "the harness's default" : arg}`;
    case "effort":
      return arg === "" ? "Effort set to the harness's own" : `Effort set to ${arg}`;
    case "new":
      return `New session with ${author}`;
    case "skills":
      return `Skills of ${author} opened`;
    case "clear":
      return "View cleared. The history is kept: the rows are only hidden here.";
    case "help":
      return helpText();
  }
}

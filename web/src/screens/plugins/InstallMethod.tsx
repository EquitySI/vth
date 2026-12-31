import type { CatalogItem, EntryRecipe } from "../../api/plugins";
import { CopyCode, Icon } from "../../design/primitives";
import css from "../../design/primitives/installmethod.module.css";
import { cliLine, familyOf, NO_TERMINAL, ownerOf, shortCommit, slugOf, type Offer } from "./model";

// How an item is installed (PLG-30, the PLG-29 design), always under what it is. Two parts, both built by the page
// from the catalog's id, kind, version, folder and commit and never from what the author wrote: the command line (the
// same call as the click, with Copy) and the by-hand steps. The one exception are the downloads of a dataset recipe, whose
// values the server checked and this page quotes for a shell. When the click and the command cannot work on this PC the
// reason shows on top, and the command stays visible.

const CLI = "vth";
const PLUGINS_HOME = "~/.vector-trading/plugins-js";
const LIST = `${CLI} plugins list`;

/** One by-hand line: a sentence, or a command to copy. */
export interface ManualLine {
  text: string;
  command: boolean;
}

export interface InstallLines {
  /** `vth plugins install kimnt93/dnse-data --version 1.0.0`. */
  cli: string;
  manual: ManualLine[];
  /** Why the click and the command cannot work on this PC; null when they can. */
  refusal: string | null;
}

const COMMAND = /^(python|vth) /;

const lineOf = (text: string): ManualLine => ({ text, command: COMMAND.test(text) });

/** Why the command cannot work here: no git, the desktop bundle, Windows, or a page that is not this PC's own. A kind
 * the page cannot pair for (`no_terminal`) still installs from the terminal, so that is no refusal. */
export function refusalOf(offer: Offer): string | null {
  return offer.state === "click" || offer.state === "pair" || offer.reason === NO_TERMINAL ? null : offer.reason;
}

/** One word of a command as a shell reads it: quoted when it holds anything but a letter, a digit or one of `._-,/`. */
export const shellWord = (text: string): string => (/^[A-Za-z0-9._,/-]+$/.test(text) ? text : `'${text.replaceAll("'", `'\\''`)}'`);

/** The downloads of a recipe as commands: the first line writes the dataset, and each later one merges into it. The
 * command has no option for a group, so a request with one has a sentence. */
function downloadsOf(name: string, recipe: EntryRecipe): string[] {
  let written = false;
  return recipe.requests.map((request) => {
    if (request.group !== null) {
      return `The group ${request.group} is read from ${request.source} when the recipe runs: use the command above.`;
    }
    const options = { id: name, source: request.source, market: request.market, interval: request.interval, symbols: request.symbols.join(","), start: request.start };
    const line = [`${CLI} data download`, ...Object.entries(options).map(([option, value]) => `--${option} ${shellWord(value)}`), ...(written ? ["--mode merge"] : [])].join(" ");
    written = true;
    return line;
  });
}

function manualOf(item: CatalogItem, version: string, recipe: EntryRecipe | null): string[] {
  const row = item.versions.find((candidate) => candidate.version === version);
  if (!row) {
    return [];
  }
  const owner = ownerOf(item.id) ?? "";
  const name = slugOf(item.id);
  const at = row.commit === null ? "" : ` at commit ${shortCommit(row.commit)}`;
  switch (familyOf(item.kind)) {
    case "js":
      return [`Copy ${row.folder ?? `plugins/${owner}/${name}/${version}`} of the community repository${at} to ${PLUGINS_HOME}/${owner}/${name}/${version}/ and run ${LIST}`];
    case "profile":
      return [
        `Copy the object under profile, not the whole file, from ${row.folder ?? ""}/profile.yaml of the community repository${at} to your profiles folder as <market_id>.yaml, with the market_id it names, then run`,
        `${CLI} profiles validate <market_id>`,
      ];
    case "execution-profile":
      // Its file is stored with a record of its version: only the command above writes both.
      return [];
    case "dataset":
      if (recipe !== null) {
        return downloadsOf(name, recipe);
      }
      return [`Read ${row.folder ?? ""}/dataset.json of the community repository${at}: the command above runs one vth data download for each request it lists.`];
    case "python": {
      const folder = row.folder ?? item.folder;
      if (row.commit === null || folder === null) {
        return [];
      }
      return [`python -m pip install --no-deps "${item.id} @ git+${item.repo_url}@${row.commit}^0#subdirectory=${folder}"`, LIST];
    }
  }
}

/** The command, the same thing by hand, and why neither can work here, for one version of one item. `recipe` is that of
 * the version when it is a dataset recipe that this PC can read. */
export function entryLines(item: CatalogItem, version: string, offer: Offer, recipe: EntryRecipe | null = null): InstallLines {
  const row = item.versions.find((candidate) => candidate.version === version);
  if (row?.built_in) {
    return { cli: cliLine(item, version), manual: [lineOf("Part of vth. Nothing to install.")], refusal: null };
  }
  return { cli: cliLine(item, version), manual: manualOf(item, version, recipe).map(lineOf), refusal: refusalOf(offer) };
}

export interface InstallMethodProps {
  lines: InstallLines;
  /** The page's Install button runs the same command; false: only a terminal does. */
  clickable: boolean;
  /** Why only a terminal runs it, where nothing beside this says so. */
  why?: string | null | undefined;
  copied: string | null;
  onCopy: (text: string) => void;
}

export function InstallMethod({ lines, clickable, why, copied, onCopy }: InstallMethodProps) {
  return (
    <section className={css.method} aria-label="How to install">
      {lines.refusal ? (
        <p className={css.refusal} role="note">
          <Icon name="alert" size={16} />
          <span>{lines.refusal}</span>
        </p>
      ) : null}
      <div className={css.part}>
        <h3 className={css.heading}>Command line</h3>
        <p className={css.note}>{clickable ? "The Install button runs this same command." : (why ?? "Run it in a terminal on the PC that runs vth.")}</p>
        <CopyCode label="Install command" value={lines.cli} wrap copied={copied === lines.cli} onCopy={() => onCopy(lines.cli)} />
      </div>
      {lines.manual.length > 0 ? (
        <div className={css.part}>
          <h3 className={css.heading}>By hand</h3>
          <ol className={css.steps}>
            {lines.manual.map((line, at) => (
              <li key={`${at}:${line.text}`}>
                {line.command ? <CopyCode label="Command" value={line.text} wrap copied={copied === line.text} onCopy={() => onCopy(line.text)} /> : line.text}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  );
}

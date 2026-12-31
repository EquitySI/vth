import { useState } from "react";
import type { CatalogTier, EntryRecipe, HarnessFacts, HarnessFile } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Badge, Button, CopyCode, Heading, Notice, Stack, Text } from "../../design/primitives";
import { WRITES_NOTE, type Review } from "./change";
import { IconLine, Quote } from "./parts/Hosts";
import { RecipeTable } from "./Recipe";
import type { Widened } from "./widened";

// The review of a market profile and of a dataset (FINAL-6705), of an execution profile and of a chat harness
// (FINAL-7609). A profile says that no code runs, where its one file is
// written and what the file holds, all of it. A dataset lists the downloads that it runs and how much of a recipe's limit
// they use. An answer of an older server has neither, and shows the file's name and the hosts alone.

/** How many lines of the file show before Show all. */
export const LINES_SHOWN = 12;

export const NO_CODE_NOTE = "A profile is a settings file: it is read, never run.";
export const PAST_BARS_NOTE = "Past bars, once: a recipe never starts a live feed.";

interface Copying {
  copied: string | null;
  onCopy: (text: string) => void;
}

/** A file of the profiles folder: its whole path when the server says it, else its name. */
export function ProfileFile({ file, path = null }: { file: string; path?: string | null }) {
  return (
    <Stack direction="row" gap={2} align="baseline" wrap>
      <Text variant="mono" verbatim>
        {path ?? file}
      </Text>
      {path === null ? <Text tone="muted">in your profiles folder</Text> : null}
    </Stack>
  );
}

/** What a profile changes, the one file it writes, and the text of that file. */
export function ProfileBody({ review, ...copying }: { review: Review } & Copying) {
  return (
    <Stack gap={4}>
      {review.text === null ? null : (
        <Notice tone="info" icon="shield" title="No code runs">
          {NO_CODE_NOTE}
        </Notice>
      )}
      <Stack gap={2}>
        <Heading level={3}>What it changes</Heading>
        <Text>{`The market rules your backtests read for ${review.market ?? "its market"}: sessions, lot size, fees and shorting.`}</Text>
        {review.file === null ? null : (
          <>
            <Heading level={3}>It writes</Heading>
            <ProfileFile file={review.file} path={review.path} />
            <Text tone="muted">{WRITES_NOTE}</Text>
          </>
        )}
      </Stack>
      {review.text === null ? null : <FileText name={review.file ?? "profile.yaml"} text={review.text} {...copying} />}
    </Stack>
  );
}

/** What an execution profile is, the one file it writes, and the text of that file. */
export function ExecutionProfileBody({ review, ...copying }: { review: Review } & Copying) {
  return (
    <Stack gap={4}>
      <Notice tone="info" icon="shield" title="No code runs">
        {NO_CODE_NOTE}
      </Notice>
      <Stack gap={2}>
        <Heading level={3}>What it changes</Heading>
        <Text>It adds one set of rules for how an order is worked. No order and no choice of an account changes.</Text>
        {review.file === null ? null : (
          <>
            <Heading level={3}>It writes</Heading>
            <Text variant="mono" verbatim>
              {review.path ?? review.file}
            </Text>
            <Text tone="muted">{WRITES_NOTE}</Text>
          </>
        )}
      </Stack>
      {review.text === null ? null : <FileText name={review.file ?? "execution-profile.yaml"} text={review.text} {...copying} />}
    </Stack>
  );
}

export const PROGRAM_NOTE = "It runs on this PC with your rights: it can do here what you can do. The plugin does not install it and signs in nowhere.";
export const PROGRAM_HOSTS_NOTE = "The program makes its own connections. This list does not name them.";
export const HARNESS_NOT_COMPARED = "vth does not say which programs, settings fields or variables are new in this version. Read all of them here.";

/** The names that the manifest gives, each on its own line as the text it is; `none` in place of an empty list. */
function Names({ names, icon, none }: { names: readonly string[]; icon: "terminal" | "file" | "sliders"; none: string }) {
  return names.length === 0 ? (
    <Text>{none}</Text>
  ) : (
    names.map((name) => (
      <IconLine key={name} icon={icon} tone="muted">
        <Text variant="mono" verbatim>
          {name}
        </Text>
      </IconLine>
    ))
  );
}

/** What a chat harness does on this PC: the program it starts, the files of that program it reads, and the variables it sets
 *  for it. An update from an older server says that these are not compared with the installed version. */
export function HarnessBody({ review, harness }: { review: Review; harness: HarnessFacts }) {
  const settings = harness.settings ?? null;
  const models = harness.models_file ?? null;
  return (
    <Stack gap={4}>
      {review.from === null || review.from === review.to || review.harness_compared ? null : <Notice tone="info" icon="info" title={HARNESS_NOT_COMPARED} />}
      <Stack gap={2}>
        <Heading level={3}>{harness.programs.length > 1 ? "The programs it starts" : "The program it starts"}</Heading>
        <Names names={harness.programs} icon="terminal" none="The package did not say which program it starts." />
        {harness.programs.length === 0 ? null : <Text tone="muted">{PROGRAM_NOTE}</Text>}
      </Stack>
      <Stack gap={2}>
        <Heading level={3}>The settings it reads</Heading>
        {settings === null ? <Text>It reads no settings of the program.</Text> : <FileRead read={settings} />}
      </Stack>
      {models === null ? null : (
        <Stack gap={2}>
          <Heading level={3}>The program's list of models it reads</Heading>
          <FileRead read={models} />
        </Stack>
      )}
      {harness.environment && harness.environment.length > 0 ? (
        <Stack gap={2}>
          <Heading level={3}>The variables it sets for the program</Heading>
          <Names names={harness.environment} icon="sliders" none="None." />
        </Stack>
      ) : null}
    </Stack>
  );
}

function FileRead({ read }: { read: HarnessFile }) {
  return (
    <>
      <Text variant="mono" verbatim>
        {settingsPath(read)}
      </Text>
      <Text tone="muted">Only these fields of that file:</Text>
      <Names names={read.fields} icon="sliders" none="None." />
    </>
  );
}

/** The part of the card "Widened" that only a chat harness has: each name under what it is for, and the words on what is sent,
 *  the old ones first. Nothing here says "new": the card also lists what could not be compared. */
export function HarnessAdded({ added }: { added: Widened }) {
  const groups = [
    { names: added.programs, icon: "terminal", label: "Starts on this PC, with your rights:" },
    { names: added.environment, icon: "sliders", label: "Sets for its program:" },
    { names: added.reads, icon: "file", label: "Reads, each file with its field:" },
  ] as const;
  return (
    <>
      {groups.map(({ names, icon, label }) =>
        names.length === 0 ? null : (
          <Stack key={label} gap={1}>
            <Text>{label}</Text>
            <Names names={names} icon={icon} none="" />
          </Stack>
        ),
      )}
      {added.sends === null ? null : (
        <Stack gap={2}>
          {added.sends.old === null ? null : <Quote by="What the installed version says is sent">{added.sends.old}</Quote>}
          <Quote by="What this version says is sent">{added.sends.new}</Quote>
        </Stack>
      )}
    </>
  );
}

/** `~/.claude/settings.json`: the folder is below the person's home folder. */
export const settingsPath = ({ folder, file }: { folder: string; file: string }): string => `~/${folder}/${file}`;

/** The text of the file as characters, its first lines until asked for all of it; Copy takes all of it. */
function FileText({ name, text, copied, onCopy }: { name: string; text: string } & Copying) {
  const [all, setAll] = useState(false);
  const lines = text.replace(/\n$/, "").split("\n");
  const long = lines.length > LINES_SHOWN;
  return (
    <Stack gap={2}>
      <Heading level={3}>The file</Heading>
      <Text size="sm" tone="muted">
        Its first line says where it came from.
      </Text>
      <CopyCode label={name} value={(all ? lines : lines.slice(0, LINES_SHOWN)).join("\n")} wrap copied={copied === text} onCopy={() => onCopy(text)} />
      {long ? (
        <Stack direction="row">
          <Button variant="link" size="sm" icon={all ? "chevronUp" : "chevronDown"} label={all ? "Show less" : "Show all"} context={name} onPress={() => setAll(!all)} />
        </Stack>
      ) : null}
    </Stack>
  );
}

/** The downloads of a recipe, and how much of its limit they use. How many symbols a group has is known when it runs. */
export function RecipeBody({ review, recipe, tier }: { review: Review; recipe: EntryRecipe; tier: CatalogTier | null }) {
  const { requests, limits } = recipe;
  const groups = [...new Set(requests.flatMap((request) => (request.group === null ? [] : [request.group])))];
  return (
    <Stack gap={2}>
      <Heading level={3}>The recipe</Heading>
      <RecipeTable label={`Recipe of ${shownName(review.id, tier)}`} recipe={recipe} />
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge label={`${requests.length} of ${limits.requests} requests`} tone="default" quiet />
        {review.symbols === null ? null : <Badge label={`${review.symbols} of ${limits.symbols} symbols`} tone="default" quiet />}
      </Stack>
      {review.symbols === null ? groups.map((group) => <Text key={group} size="sm" tone="muted">{`The group ${group} is counted when it runs, ${limits.symbols} symbols at most`}</Text>) : null}
      <Notice tone="info" icon="info" title={PAST_BARS_NOTE} />
    </Stack>
  );
}

import { shownName } from "../../design/contract/pluginIds";
import type { ProfileRow } from "../../design/contract/profiles";
import { Button, Facts, Notice, Sheet, Stack, Text, type FactGroup } from "../../design/primitives";
import { profileBadges } from "./badges";
import { problemCount } from "./format";
import { SOURCE_WORDS, sourceOf } from "./model";
import { ProblemList } from "./ProblemList";
import { fileGroup, ruleGroups } from "./rules";
import { limitsOf } from "./words";

// The rules a backtest with this profile runs under, as compact groups (Market, Orders, Costs, Shorting and
// leverage, what it leaves out, File), with the two things a person does next. A file that does not load shows
// its problems and no rules.

export interface ProfileSheetProps {
  row: ProfileRow;
  /** False where the screen's title is already the id (the phone). */
  heading: boolean;
  /** Backtests start at the PC: the tablet and the phone read only. */
  readOnly: boolean;
  onBacktest: (id: string) => void;
  onCheck: () => void;
  /** Open the plugin that installed the profile (PC). */
  onPlugin?: ((plugin: string) => void) | undefined;
}

export function ProfileSheet({ row, heading, readOnly, onBacktest, onCheck, onPlugin }: ProfileSheetProps) {
  const profile = row.valid ? row.profile : null;
  const limits = limitsOf(row.id);
  const { plugin, tier } = sourceOf(row);
  const own: FactGroup[] =
    profile && limits.own.length > 0
      ? [
          {
            title: "Not modelled",
            rows: [],
            after: (
              <Stack gap={1}>
                {limits.own.map((line) => (
                  <Text key={line} size="sm">
                    {line}
                  </Text>
                ))}
              </Stack>
            ),
          },
        ]
      : [];
  return (
    <Sheet
      label={`Rules of ${row.id}`}
      title={heading ? row.id : undefined}
      badges={profileBadges(row)}
      summary={
        <Stack gap={2}>
          {row.profile?.description ? (
            <Text size="sm" tone="muted">
              {row.profile.description}
            </Text>
          ) : null}
          {plugin ? (
            <Notice
              tone="info"
              title={`${SOURCE_WORDS[tier]} profile from the plugin ${shownName(plugin, tier)}`}
              {...(onPlugin && !readOnly ? { secondaryAction: { label: "Open its plugin", onPress: () => onPlugin(plugin) } } : {})}
            >
              {`${tier === "official" ? "An official" : "A community"} profile is a YAML file of rules: fees, lot size, leverage and sessions, with no code.`}
            </Notice>
          ) : null}
          {row.valid ? null : (
            <Stack gap={2}>
              <Notice tone="danger" title={`The file does not load (${problemCount(row)})`}>
                No backtest can use it. Fix the fields below, then check the profile again.
              </Notice>
              <ProblemList problems={row.problems} label="Problems, by field" />
            </Stack>
          )}
        </Stack>
      }
      actions={
        readOnly ? (
          <Text size="sm" tone="muted">
            Backtests start and profiles are checked on the PC.
          </Text>
        ) : (
          <>
            {row.valid ? <Button label="Backtest with this profile" icon="play" size="sm" onPress={() => onBacktest(row.id)} /> : null}
            <Button label="Check a profile" icon="check" variant="secondary" size="sm" popup="dialog" onPress={onCheck} />
          </>
        )
      }
    >
      <Facts groups={[...(profile ? ruleGroups(profile, row) : []), ...own, fileGroup(row)]} />
    </Sheet>
  );
}

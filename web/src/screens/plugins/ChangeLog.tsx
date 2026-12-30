import { useState } from "react";
import type { CatalogEntryText, CatalogItem } from "../../api/plugins";
import { Badge, Button, Heading, Stack, Text } from "../../design/primitives";
import css from "../../design/primitives/versionlog.module.css";
import { PlainText } from "./parts/Words";

// What changed (FINAL-6703): a block for each version with a note, newest first, its text as one React text node, so `<b>`
// shows as the characters it is. The version on the page and a withdrawn one are marked. The words are those of the
// issue, so the design's `VersionLog`, which has others, lends its looks only.

export const CHANGELOG_LIMIT = 20_000;
/** How many versions show before Show all. */
export const CHANGELOG_VISIBLE = 5;

export function ChangeLog({ item, entry, version }: { item: CatalogItem; entry: Pick<CatalogEntryText, "changelog" | "changes">; version: string }) {
  const [open, setOpen] = useState(false);
  const changes = entry.changes ?? [];
  const withdrawn = new Set(item.versions.filter((row) => row.yanked).map((row) => row.version));
  const shown = open ? changes : changes.slice(0, CHANGELOG_VISIBLE);
  return (
    <Stack gap={2}>
      <Heading level={2}>Changelog</Heading>
      {changes.length > 0 ? (
        <div className={css.log}>
          <ol className={css.list} aria-label="Changelog">
            {shown.map((change) => (
              <li key={change.version} className={css.section} data-chosen={change.version === version || undefined}>
                <div className={css.head}>
                  <span className={css.version} translate="no" dir="ltr">
                    {change.version}
                  </span>
                  {change.version === version ? <Badge label="Shown" tone="info" icon="check" quiet /> : null}
                  {withdrawn.has(change.version) ? <Badge label="Withdrawn" tone="warning" icon="alert" quiet /> : null}
                </div>
                <div className={css.text} lang="en" dir="auto" translate="no">
                  {change.text}
                </div>
              </li>
            ))}
          </ol>
          {changes.length > CHANGELOG_VISIBLE ? (
            <div>
              <Button variant="link" size="sm" icon={open ? "chevronUp" : "chevronDown"} label={open ? "Show fewer" : `Show all ${changes.length}`} context="Changelog" onPress={() => setOpen(!open)} />
            </div>
          ) : null}
        </div>
      ) : entry.changelog === null ? (
        <Text tone="muted">The author wrote no changelog.</Text>
      ) : (
        // an entry of a version 1 catalog: one text file that names no version by a rule
        <PlainText label="Changelog" text={entry.changelog} limit={CHANGELOG_LIMIT} expanded={open} onToggle={() => setOpen(!open)} />
      )}
    </Stack>
  );
}

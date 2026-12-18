import { Badge } from "./feedback";
import { Button } from "./controls";
import css from "./versionlog.module.css";

// The changelog of an entry (PLG-29): one section per version, newest first, each the plain text its author wrote
// (line breaks kept, nothing read as markup). The version the page shows is marked. A long log shows its first
// sections and Show all.

export interface VersionLogSection {
  version: string;
  /** The date, as a person reads it: `Released 3 Dec 2026`. */
  released: string;
  text: string;
  /** The version the page is on: marked with a word and a shape. */
  chosen?: boolean | undefined;
  /** The author withdrew it. */
  withdrawn?: boolean | undefined;
}

export interface VersionLogProps {
  label: string;
  sections: readonly VersionLogSection[];
  /** How many sections show before Show all. */
  visible: number;
  expanded: boolean;
  onToggle: () => void;
}

export function VersionLog({ label, sections, visible, expanded, onToggle }: VersionLogProps) {
  const shown = expanded ? sections : sections.slice(0, visible);
  const hidden = sections.length - shown.length;
  return (
    <div className={css.log}>
      <ol className={css.list} aria-label={label}>
        {shown.map((section) => (
          <li key={section.version} className={css.section} data-chosen={section.chosen || undefined}>
            <div className={css.head}>
              <span className={css.version} translate="no" dir="ltr">
                {section.version}
              </span>
              <span className={css.date}>{section.released}</span>
              {section.chosen ? <Badge label="Shown on this page" tone="info" icon="check" quiet /> : null}
              {section.withdrawn ? <Badge label="Withdrawn" tone="warning" icon="alert" quiet /> : null}
            </div>
            <div className={css.text} dir="auto" translate="no">
              {section.text}
            </div>
          </li>
        ))}
      </ol>
      {sections.length > visible ? (
        <div>
          <Button
            variant="link"
            size="sm"
            icon={expanded ? "chevronUp" : "chevronDown"}
            label={expanded ? "Show fewer versions" : `Show all ${sections.length} versions`}
            context={label}
            onPress={onToggle}
          />
          {hidden > 0 ? <span className={css.hidden}>{`${hidden} more not shown`}</span> : null}
        </div>
      ) : null}
    </div>
  );
}

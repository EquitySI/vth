import type { AvatarArt } from "../contract/agents";
import { Avatar } from "./avatar";
import { useDevice } from "./device";
import { HarnessIcon, harnessLabel } from "./harnessicon";
import { Icon } from "./icons";
import css from "./agentcard.module.css";

// A template agent as a card (UX-06): its mark, the role, the department, one line of what it does, the harness and model
// it starts on, and the skills it starts with (at most four, then "+2"). In the first run's grid a card is picked or not
// (a toggle); in the New agent dialog a short list of rows is a radio group. A role the app cannot give yet is greyed,
// says why and has no control.

const MOST_SKILLS = 4;

export interface AgentCardProps {
  name: string;
  job: string;
  department: string;
  art: AvatarArt;
  harness: string;
  /** The harness as the PC shows it; left out, the word of its mark, or its name. */
  harnessName?: string | undefined;
  model: string;
  /** The names of the skills it starts with. */
  skills: readonly string[];
  /** The head of its department. */
  head?: boolean | undefined;
  available?: boolean | undefined;
  /** Why it cannot be hired. */
  reason?: string | null | undefined;
  /** "card" in the grid, "row" in a list. */
  look?: "card" | "row" | undefined;
  /** toggle: picked or not (`selected`); radio: one of a group; none: only looked at. */
  mode?: "toggle" | "radio" | "none" | undefined;
  selected?: boolean | undefined;
  onSelect?: (() => void) | undefined;
  /** A small word at the end of the title line: "Hiring...". */
  note?: string | undefined;
}

export function AgentCard(props: AgentCardProps) {
  const { name, job, department, art, harness, harnessName, model, skills, head, available = true, reason, look = "card", mode = "none", selected = false, onSelect, note } = props;
  const { platform } = useDevice();
  const shown = skills.slice(0, MOST_SKILLS);
  const more = skills.length - shown.length;
  const pick =
    mode !== "none" && available ? (
      <span className={css.mark} data-on={selected || undefined} data-radio={mode === "radio" || undefined} aria-hidden="true">
        {selected ? <Icon name="check" size={14} /> : null}
      </span>
    ) : null;
  const engine = [harnessName || harnessLabel(harness), model].filter((part) => part !== "").join(" · ");
  const line = (
    <>
      {pick}
      <Avatar name={name} size={28} art={art} />
      <span className={css.rowText}>
        <span className={css.name} dir="auto">
          {name}
        </span>
        <span className={css.job} title={job}>
          {job}
        </span>
      </span>
      <span className={css.engine}>
        {harness === "" ? null : <HarnessIcon harness={harness} size={16} decorative />}
        <span translate="no">{engine}</span>
      </span>
    </>
  );
  const body = look === "row" ? line : (
    <>
      <span className={css.top}>
        <Avatar name={name} size={40} art={art} />
        <span className={css.titles}>
          <span className={css.name} dir="auto">
            {name}
          </span>
          <span className={css.dept}>{head ? `${department} · Head` : department}</span>
        </span>
        {note ? <span className={css.note}>{note}</span> : null}
        {pick}
      </span>
      <span className={css.job} title={job}>
        {job}
      </span>
      {available ? (
        <>
          <span className={css.engine}>
            {harness === "" ? null : <HarnessIcon harness={harness} size={16} decorative />}
            <span translate="no">{engine}</span>
          </span>
          {shown.length > 0 ? (
            <span className={css.chips}>
              {shown.map((skill) => (
                <span key={skill} className={css.chip}>
                  {skill}
                </span>
              ))}
              {more > 0 ? <span className={css.chip} data-more="">{`+${more}`}</span> : null}
            </span>
          ) : null}
        </>
      ) : (
        <span className={css.reason}>
          <Icon name="lock" size={14} />
          <span>{reason}</span>
        </span>
      )}
    </>
  );
  if (mode === "none" || !available) {
    return (
      <div className={css.card} data-look={look} data-platform={platform} data-unavailable={available ? undefined : ""} role="group" aria-label={name}>
        {body}
        {available ? null : <span className={css.soon}>Not available yet</span>}
      </div>
    );
  }
  return (
    <button
      type="button"
      className={css.card}
      data-look={look}
      data-platform={platform}
      data-selected={selected || undefined}
      role={mode === "radio" ? "radio" : undefined}
      aria-checked={mode === "radio" ? selected : undefined}
      aria-pressed={mode === "toggle" ? selected : undefined}
      onClick={onSelect}
    >
      {body}
    </button>
  );
}

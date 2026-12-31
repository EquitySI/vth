import { useId, type CSSProperties, type ReactNode } from "react";
import { themes, type ThemeName } from "../tokens/tokens";
import css from "./appsettings.module.css";
import { Icon, type IconName } from "./icons";

// The pieces of Settings on a phone and a tablet: the mark of a group's row, choices as tiles with a drawing of what each
// one does, and the drawing of a theme. The drawings are for the eye only: every tile has its name.

/** The mark at the start of a group's row. */
export function RowIcon({ name }: { name: IconName }) {
  return (
    <span className={css.rowIcon} aria-hidden="true">
      <Icon name={name} size={20} />
    </span>
  );
}

export interface TileOption<T extends string> {
  value: T;
  label: string;
  art: ReactNode;
}

export interface TileChoiceProps<T extends string> {
  /** The question; the section's heading says it on the page already, so it is read and not drawn. */
  label: string;
  value: T;
  options: readonly TileOption<T>[];
  onChange: (value: T) => void;
}

/** One of a few, each a tile: radio buttons, so the arrow keys move between them. The chosen one has a ring and a check mark. */
export function TileChoice<T extends string>({ label, value, options, onChange }: TileChoiceProps<T>) {
  const name = useId();
  return (
    <fieldset className={css.tiles}>
      <legend className={css.hidden}>{label}</legend>
      {options.map((option) => (
        <label key={option.value} className={css.tile}>
          <input type="radio" className={css.radio} name={name} value={option.value} checked={option.value === value} onChange={() => onChange(option.value)} />
          <span className={css.art} aria-hidden="true">
            {option.art}
          </span>
          <span className={css.tileText}>
            <span className={css.tileLabel}>{option.label}</span>
          </span>
          <span className={css.tick} aria-hidden="true">
            <Icon name="check" size={16} />
          </span>
        </label>
      ))}
    </fieldset>
  );
}

/** The colours a sample of a theme is drawn in, whatever theme the page has. */
function coloursOf(theme: ThemeName): CSSProperties {
  const { app, text } = themes[theme];
  return {
    "--color-app-page": app.page,
    "--color-app-card": app.card,
    "--color-text-default": text.default,
    "--color-text-muted": text.muted,
    "--color-text-link": text.link,
  } as CSSProperties;
}

/** A small page in the colours of a theme; "auto" is half of each. */
export function ThemeArt({ theme }: { theme: "auto" | ThemeName }) {
  const parts: ThemeName[] = theme === "auto" ? ["light", "dark"] : [theme];
  return (
    <span className={css.themeArt}>
      {parts.map((part) => (
        <span key={part} className={css.themePart} style={coloursOf(part)}>
          <span className={css.page}>
            <span className={css.pageTitle} />
            <span className={css.pageCard}>
              <span className={css.pageLine} />
              <span className={css.pageLine} data-short="" />
              <span className={css.pageMark} />
            </span>
          </span>
        </span>
      ))}
    </span>
  );
}

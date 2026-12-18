import { Icon, isIconName, type IconName } from "./icons";
import css from "./cover.module.css";

// The picture of a catalog entry (PLG-29): a repository file of 1280 x 720 that the real page shows with `<img>`. This
// design adds no binary file, so the primitive draws a mock picture from tokens: one of six tones, the entry's icon and
// its title, in a 16:9 box. The title is part of the picture, as it would be in the repository's file: it is generated
// content of the stylesheet (`data-title`), not text of the page, so it is neither read nor counted as a visible label. It never loads an image from anywhere. The three states of a picture are drawn here: loading
// (a quiet block), failed (the alt text and "Image unavailable") and ok.

/** Where the picture is used: the list row (96 x 54), the detail's main picture (the width it is given, 16:9), a
 * screenshot of the strip (128 x 72) and the marketplace card's compact tile (a 40 px square: the icon and the tone,
 * no title; the cover itself is only on the detail). */
export type CoverSize = "row" | "hero" | "shot" | "tile";

export type CoverState = "ok" | "loading" | "failed";

export interface CoverProps {
  /** The mock picture's tone, 0 to 5: which chart colour tints it. */
  tone: number;
  /** The entry's title, drawn in the larger sizes. */
  title: string;
  /** A name of this design's icon set. */
  icon: string;
  size?: CoverSize | undefined;
  state?: CoverState | undefined;
  /** The alt text: what the picture shows, 10 to 140 characters. It is the picture's name, and in the failed state the text in the box. */
  alt: string;
}

const TONES = 6;
const FALLBACK: IconName = "puzzle";

export function Cover({ tone, title, icon, size = "row", state = "ok", alt }: CoverProps) {
  const name = isIconName(icon) ? icon : FALLBACK;
  const step = ((Math.round(tone) % TONES) + TONES) % TONES;
  if (state === "loading") {
    return <span className={css.cover} data-size={size} data-state="loading" role="img" aria-label={alt} aria-busy="true" />;
  }
  if (state === "failed") {
    return (
      <span className={css.cover} data-size={size} data-state="failed" role="img" aria-label={`${alt}. Image unavailable`}>
        <Icon name="alert" size={size === "row" || size === "tile" ? 14 : 20} />
        {size === "shot" || size === "tile" ? null : (
          <span className={css.failed} aria-hidden="true">
            <span className={css.reason}>Image unavailable</span>
            {size === "hero" ? <span className={css.alt}>{alt}</span> : null}
          </span>
        )}
      </span>
    );
  }
  return (
    <span className={css.cover} data-size={size} data-state="ok" data-tone={step} role="img" aria-label={alt}>
      <Icon name={name} size={size === "hero" ? 32 : size === "tile" ? 20 : 24} />
      {size === "row" || size === "tile" ? null : <span className={css.title} aria-hidden="true" data-title={title} />}
    </span>
  );
}

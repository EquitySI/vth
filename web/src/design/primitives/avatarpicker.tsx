import { useCallback, useEffect, useId, useRef, useState, type ClipboardEvent, type KeyboardEvent } from "react";
import type { AvatarArt } from "../contract/agents";
import { AVATAR_STYLES } from "../contract/agents";
import { Avatar, AVATAR_TINTS, type AvatarSize } from "./avatar";
import { ART_STYLE_NAMES } from "./avatarart";
import { AvatarCrop } from "./avatarcrop";
import { START_CROP, canvasDraw, cropToPng, loadPicture, sourceProblem, type Crop, type LoadedPicture } from "./avatarimage";
import { Button } from "./controls";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import { useDevice } from "./device";
import { themes } from "../tokens/tokens";
import css from "./avatarpicker.module.css";

// The avatar picker (UX-05 A1): a large avatar with a pencil badge that opens a popover. In it: a carousel of generated
// marks (eight styles drawn from the name, the current one big and its neighbours smaller, previous and next arrows),
// a row of backgrounds (the name's own, the six tints and a colour of one's own), and "Upload or paste". A chosen or pasted picture is read in the
// browser (a bar with the file's name and Cancel), cropped to a square (AvatarCrop) and drawn again as a small PNG: that PNG
// is the picture. Not an image, or over 2 MB, is said in words. "Use the generated mark" takes it back. A choice counts at
// once.

/** What an agent's picture is: its mark, and over it a picture as a `data:` address, or null. */
export interface AvatarValue {
  art: AvatarArt;
  picture: string | null;
}

export interface AvatarPickerProps {
  /** The name the default is made from, and the avatar's accessible name. */
  name: string;
  value: AvatarValue;
  onChange: (value: AvatarValue) => void;
  size?: AvatarSize | undefined;
  /** "Change" beside it, as the page's header has it. */
  caption?: string | undefined;
  /** Why the last choice was not kept, in words. */
  problem?: string | null | undefined;
  defaultOpen?: boolean | undefined;
  disabled?: boolean | undefined;
}

/** A file on its way: read (`progress`), then cropped. */
interface Chosen {
  name: string;
  progress: number;
  loaded: LoadedPicture | null;
}

const SWATCHES = Array.from({ length: AVATAR_TINTS }, (_, at) => at);
const NEIGHBOURS = [-2, -1, 0, 1, 2] as const;
const SIZES: Record<number, AvatarSize> = { 0: 56, 1: 32, 2: 24 };

const wrap = (style: number): number => ((style % AVATAR_STYLES) + AVATAR_STYLES) % AVATAR_STYLES;

/** The generated default of a name: style 0 follows the name. */
export const generatedArt = (art: AvatarArt): AvatarArt => ({ ...art, picture: null, custom: null, tint: null });

/** Where the browser's colour picker starts while the agent has no colour of its own: a plain grey, since a browser tells
 * of a colour only when it is another one than at the start. */
const FIRST_COLOUR = themes.light.text.faint;

const TOO_HEAVY = "This picture stays over 256 KiB as a PNG. Pick a simpler one.";

export function AvatarPicker({ name, value, onChange, size = 56, caption, problem, defaultOpen = false, disabled }: AvatarPickerProps) {
  const { art } = value;
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [crop, setCrop] = useState<Crop>(START_CROP);
  const reading = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const colour = useRef<HTMLInputElement>(null);
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start", platform === "app");
  const active = art.style;
  const hasPicture = value.picture !== null;
  const generated = !hasPicture && art.custom === null && art.tint === null && art.style === 0;
  const view = chosen === null ? "pick" : chosen.loaded === null ? "reading" : "crop";

  useEffect(() => () => reading.current?.abort(), []);
  useEffect(() => {
    if (open && view === "pick") {
      document.getElementById(`${id}-carousel`)?.focus();
    }
  }, [open, view, id]);

  const back = () => {
    reading.current?.abort();
    reading.current = null;
    setChosen(null);
    setError(null);
  };
  const choose = (file: File) => {
    const refused = sourceProblem(file);
    if (refused) {
      setError(refused);
      return;
    }
    const stop = new AbortController();
    reading.current = stop;
    setError(null);
    setCrop(START_CROP);
    setChosen({ name: file.name || "pasted-image.png", progress: 0, loaded: null });
    const mine = (change: (was: Chosen) => Chosen | null) => {
      if (!stop.signal.aborted) {
        setChosen((was) => (was === null ? null : change(was)));
      }
    };
    loadPicture(file, (progress) => mine((was) => ({ ...was, progress })), stop.signal).then(
      (loaded) => mine((was) => ({ ...was, progress: 1, loaded })),
      (failure: unknown) => {
        mine(() => null);
        setError(failure instanceof Error ? failure.message : null);
      },
    );
  };
  const mark = (next: AvatarArt) => {
    setError(null);
    onChange({ art: { ...next, picture: null }, picture: null });
  };
  const keep = (loaded: LoadedPicture) => {
    const png = cropToPng(loaded, crop, canvasDraw(loaded.image));
    if (png === null) {
      setError(TOO_HEAVY);
      return;
    }
    onChange({ art, picture: png });
    back();
  };
  const onPaste = (event: ClipboardEvent) => {
    const pasted = Array.from(event.clipboardData.files)[0];
    if (pasted && view === "pick") {
      event.preventDefault();
      choose(pasted);
    }
  };
  const step = (by: number) => mark({ ...art, style: wrap(active + by) });
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      step(event.key === "ArrowRight" ? 1 : -1);
    }
  };
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-size={size}
        aria-label={`Change the avatar of ${name || "this agent"}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        disabled={disabled}
        onClick={() => setOpen((was) => !was)}
      >
        <Avatar name={name || "Agent"} size={size} art={art} src={value.picture ?? undefined} />
        <span className={css.badge} aria-hidden="true">
          <Icon name="edit" size={14} />
        </span>
        {caption ? <span className={css.caption}>{caption}</span> : null}
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div
            id={`${id}-popup`}
            className={`${menu.popup} ${css.popup}`}
            ref={popup}
            style={style}
            role="dialog"
            aria-label="Avatar"
            data-sheet={sheet || undefined}
            data-platform={platform}
            onPaste={onPaste}
          >
            {chosen?.loaded ? (
              <AvatarCrop
                name={chosen.name}
                src={chosen.loaded.src}
                width={chosen.loaded.width}
                height={chosen.loaded.height}
                value={crop}
                onChange={setCrop}
                onCancel={back}
                onSave={() => chosen.loaded && keep(chosen.loaded)}
                error={error}
              />
            ) : chosen ? (
              <div className={css.uploading} role="status">
                <span className={css.uploadName} translate="no">
                  {chosen.name}
                </span>
                <span>Uploading</span>
                <span className={css.bar} aria-hidden="true">
                  <span className={css.fill} style={{ width: `${Math.round(chosen.progress * 100)}%` }} />
                </span>
                <Button variant="ghost" size="sm" label="Cancel" onPress={back} />
              </div>
            ) : (
              <>
                <div className={css.section}>
                  <div className={css.heading}>Mark</div>
                  <div className={css.carousel} role="group" aria-roledescription="carousel" aria-label="Marks">
                    <button type="button" className={css.arrow} aria-label="Previous mark" onClick={() => step(-1)}>
                      <Icon name="chevronLeft" size={16} />
                    </button>
                    <div className={css.track} role="radiogroup" aria-label={`${ART_STYLE_NAMES[wrap(active)] ?? ""}, ${wrap(active) + 1} of ${AVATAR_STYLES}`}>
                      {NEIGHBOURS.map((offset) => {
                        const style = wrap(active + offset);
                        const current = offset === 0;
                        return (
                          <button
                            key={offset}
                            type="button"
                            className={css.slide}
                            data-current={current || undefined}
                            id={current ? `${id}-carousel` : undefined}
                            role="radio"
                            aria-checked={current}
                            tabIndex={current ? 0 : -1}
                            aria-label={ART_STYLE_NAMES[style] ?? ""}
                            onKeyDown={onKey}
                            onClick={() => mark({ ...art, style })}
                          >
                            <Avatar name={name || "Agent"} size={SIZES[Math.abs(offset)] ?? 24} art={{ ...art, style }} />
                          </button>
                        );
                      })}
                    </div>
                    <button type="button" className={css.arrow} aria-label="Next mark" onClick={() => step(1)}>
                      <Icon name="chevronRight" size={16} />
                    </button>
                  </div>
                  <div className={css.styleName} aria-hidden="true">{`${ART_STYLE_NAMES[wrap(active)] ?? ""} · ${wrap(active) + 1} of ${AVATAR_STYLES}`}</div>
                </div>
                <div className={css.section}>
                  <div className={css.heading} id={`${id}-swatches`}>
                    Background
                  </div>
                  <div className={css.swatches} role="radiogroup" aria-labelledby={`${id}-swatches`}>
                    <button
                      type="button"
                      className={css.swatch}
                      data-auto=""
                      role="radio"
                      aria-checked={art.tint === null && art.custom === null}
                      aria-label="Follow the name"
                      title="Follow the name"
                      onClick={() => mark({ ...art, tint: null, custom: null })}
                    >
                      <Icon name="refresh" size={14} />
                    </button>
                    {SWATCHES.map((tint) => (
                      <button
                        key={tint}
                        type="button"
                        className={css.swatch}
                        data-tint={tint}
                        role="radio"
                        aria-checked={art.custom === null && art.tint === tint}
                        aria-label={`Tint ${tint + 1}`}
                        title={`Tint ${tint + 1}`}
                        onClick={() => mark({ ...art, tint, custom: null })}
                      >
                        {art.custom === null && art.tint === tint ? <Icon name="check" size={14} /> : null}
                      </button>
                    ))}
                    <button
                      type="button"
                      className={css.swatch}
                      data-custom={art.custom ? "" : undefined}
                      role="radio"
                      aria-checked={art.custom !== null}
                      aria-label="Your own colour"
                      title="Your own colour"
                      style={art.custom ? { background: art.custom } : undefined}
                      onClick={() => colour.current?.click()}
                    >
                      <Icon name={art.custom ? "check" : "plus"} size={14} />
                    </button>
                    <input
                      ref={colour}
                      className={css.native}
                      type="color"
                      tabIndex={-1}
                      aria-hidden="true"
                      value={art.custom ?? FIRST_COLOUR}
                      onChange={(event) => mark({ ...art, tint: null, custom: event.target.value })}
                    />
                  </div>
                </div>
                <div className={css.section}>
                  <div className={css.heading}>Upload or paste</div>
                  <div className={css.upload}>
                    <Button label="Upload a picture" icon="upload" size="sm" variant="secondary" onPress={() => input.current?.click()} />
                    <span className={css.hint}>or paste an image</span>
                    <input
                      ref={input}
                      className={css.native}
                      type="file"
                      accept="image/*"
                      aria-label="Picture file"
                      tabIndex={-1}
                      onChange={(event) => {
                        const picked = event.target.files?.[0];
                        if (picked) {
                          choose(picked);
                        }
                        event.target.value = "";
                      }}
                    />
                  </div>
                  <div className={css.hint}>PNG, JPG or SVG, up to 2 MB.</div>
                  {(error ?? problem) ? (
                    <div className={css.error} role="alert">
                      <Icon name="alert" size={14} />
                      <span>{error ?? problem}</span>
                    </div>
                  ) : null}
                </div>
                {hasPicture || !generated ? (
                  <div className={css.footer}>
                    <Button label="Use the generated mark" variant="link" size="sm" onPress={() => mark(generatedArt(art))} />
                  </div>
                ) : null}
              </>
            )}
          </div>
        </Portal>
      ) : null}
    </>
  );
}

import { useCallback, useEffect, useId, useRef, useState, type ClipboardEvent, type KeyboardEvent } from "react";
import type { AvatarArt } from "../contract/agents";
import { AVATAR_STYLES } from "../contract/agents";
import { Avatar, AVATAR_TINTS, type AvatarSize } from "./avatar";
import { ART_STYLE_NAMES, artTint } from "./avatarart";
import { AvatarCrop, type CropValue } from "./avatarcrop";
import { Button } from "./controls";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import { useDevice } from "./device";
import css from "./avatarpicker.module.css";

// The avatar picker (UX-05 A1): a large avatar with a pencil badge that opens a popover. In it: a carousel of generated
// marks (eight styles drawn from the name, the current one big and its neighbours smaller, previous and next arrows),
// a row of background swatches (the six tints, "Auto" and a custom colour), and "Upload or paste". A chosen or pasted
// file is not read: it becomes a mock picture named after the file, and goes through a crop step (a square frame, a zoom
// slider, Save and Cancel). Not an image, or over 2 MB, is said in words. "Use the generated mark" takes it back.

/** The most a picture may weigh: 2 MB. */
export const MAX_PICTURE_BYTES = 2 * 1024 * 1024;

export interface FileMeta {
  name: string;
  type: string;
  bytes: number;
}

/** What is wrong with a file, in words, or null when it can be an avatar. */
export function pictureProblem(file: FileMeta): string | null {
  if (!file.type.startsWith("image/")) {
    return "That file is not an image. Pick a PNG, a JPG or an SVG.";
  }
  if (file.bytes > MAX_PICTURE_BYTES) {
    return "That picture is over 2 MB. Pick a smaller one.";
  }
  return null;
}

export type PickerView = "pick" | "uploading" | "crop";

/** Where the picker starts: the gallery draws each step. */
export interface PickerStart {
  view?: PickerView | undefined;
  /** The file being cropped or uploaded. */
  file?: string | undefined;
  /** 0 to 1 while uploading. */
  progress?: number | undefined;
  error?: string | undefined;
}

export interface AvatarPickerProps {
  /** The name the default is made from, and the avatar's accessible name. */
  name: string;
  art: AvatarArt;
  onChange: (art: AvatarArt) => void;
  size?: AvatarSize | undefined;
  /** "Change" beside it, as the page's header has it. */
  caption?: string | undefined;
  defaultOpen?: boolean | undefined;
  start?: PickerStart | undefined;
  disabled?: boolean | undefined;
}

const SWATCHES = Array.from({ length: AVATAR_TINTS }, (_, at) => at);
const NEIGHBOURS = [-2, -1, 0, 1, 2] as const;
const SIZES: Record<number, AvatarSize> = { 0: 56, 1: 32, 2: 24 };

const wrap = (style: number): number => ((style % AVATAR_STYLES) + AVATAR_STYLES) % AVATAR_STYLES;

/** The art with a mock picture of this file name. */
export const withPicture = (art: AvatarArt, name: string, crop: CropValue): AvatarArt => ({ ...art, picture: { name, zoom: crop.zoom, x: crop.x, y: crop.y } });

/** The generated default of a name: style 0 follows the name. */
export const generatedArt = (art: AvatarArt): AvatarArt => ({ ...art, picture: null, custom: null, tint: null });

export function AvatarPicker({ name, art, onChange, size = 56, caption, defaultOpen = false, start, disabled }: AvatarPickerProps) {
  const { platform } = useDevice();
  const id = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [view, setView] = useState<PickerView>(start?.view ?? "pick");
  const [file, setFile] = useState<string | null>(start?.file ?? null);
  const [progress, setProgress] = useState(start?.progress ?? 0);
  const [error, setError] = useState<string | null>(start?.error ?? null);
  const [crop, setCrop] = useState<CropValue>({ zoom: 1.4, x: 0, y: 0 });
  const input = useRef<HTMLInputElement>(null);
  const color = useRef<HTMLInputElement>(null);
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start", platform === "app");
  const active = art.style;
  const hasPicture = art.picture !== null;
  const generated = !hasPicture && art.custom === null && art.tint === null && art.style === 0;

  // The upload is a mock: a bar fills in under a second, then the crop step opens.
  useEffect(() => {
    if (view !== "uploading" || start?.view === "uploading") {
      return undefined;
    }
    const timer = setInterval(() => {
      setProgress((was) => {
        if (was >= 1) {
          clearInterval(timer);
          setView("crop");
          return 1;
        }
        return Math.min(1, was + 0.34);
      });
    }, 160);
    return () => clearInterval(timer);
  }, [view, start?.view]);
  useEffect(() => {
    if (open && view === "pick") {
      document.getElementById(`${id}-carousel`)?.focus();
    }
  }, [open, view, id]);

  const choose = (candidate: FileMeta) => {
    const problem = pictureProblem(candidate);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setFile(candidate.name);
    setProgress(0);
    setCrop({ zoom: 1.4, x: 0, y: 0 });
    setView("uploading");
  };
  const onPaste = (event: ClipboardEvent) => {
    const pasted = Array.from(event.clipboardData.files)[0];
    if (pasted) {
      event.preventDefault();
      choose({ name: pasted.name || "pasted-image.png", type: pasted.type, bytes: pasted.size });
    }
  };
  const step = (by: number) => onChange({ ...art, style: wrap(active + by), picture: null });
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      step(event.key === "ArrowRight" ? 1 : -1);
    }
  };
  const back = () => {
    setView("pick");
    setFile(null);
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
        <Avatar name={name || "Agent"} size={size} art={art} />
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
            {view === "crop" && file ? (
              <AvatarCrop
                name={file}
                value={crop}
                onChange={setCrop}
                onCancel={back}
                onSave={() => {
                  onChange(withPicture(art, file, crop));
                  back();
                }}
              />
            ) : view === "uploading" && file ? (
              <div className={css.uploading} role="status">
                <span className={css.uploadName} translate="no">
                  {file}
                </span>
                <span>Uploading</span>
                <span className={css.bar} aria-hidden="true">
                  <span className={css.fill} style={{ width: `${Math.round(progress * 100)}%` }} />
                </span>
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
                            onClick={() => onChange({ ...art, style, picture: null })}
                          >
                            <Avatar name={name || "Agent"} size={SIZES[Math.abs(offset)] ?? 24} art={{ ...art, style, picture: null }} />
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
                      onClick={() => onChange({ ...art, tint: null, custom: null, picture: null })}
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
                        onClick={() => onChange({ ...art, tint, custom: null, picture: null })}
                      >
                        {art.custom === null && artTint(art) === tint && art.tint !== null ? <Icon name="check" size={14} /> : null}
                      </button>
                    ))}
                    <button
                      type="button"
                      className={css.swatch}
                      data-custom={art.custom ? "" : undefined}
                      role="radio"
                      aria-checked={art.custom !== null}
                      aria-label="Custom colour"
                      title="Custom colour"
                      style={art.custom ? { background: art.custom } : undefined}
                      onClick={() => color.current?.click()}
                    >
                      {art.custom ? <Icon name="check" size={14} /> : <Icon name="plus" size={14} />}
                    </button>
                    <input
                      ref={color}
                      className={css.native}
                      type="color"
                      tabIndex={-1}
                      aria-hidden="true"
                      onChange={(event) => onChange({ ...art, custom: event.target.value, picture: null })}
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
                      tabIndex={-1}
                      aria-hidden="true"
                      onChange={(event) => {
                        const picked = event.target.files?.[0];
                        if (picked) {
                          choose({ name: picked.name, type: picked.type, bytes: picked.size });
                        }
                        event.target.value = "";
                      }}
                    />
                  </div>
                  <div className={css.hint}>PNG, JPG or SVG, up to 2 MB.</div>
                  {error ? (
                    <div className={css.error} role="alert">
                      <Icon name="alert" size={14} />
                      <span>{error}</span>
                    </div>
                  ) : null}
                </div>
                {hasPicture || !generated ? (
                  <div className={css.footer}>
                    <Button label="Use the generated mark" variant="link" size="sm" onPress={() => onChange(generatedArt(art))} />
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

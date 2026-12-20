import { useEffect, useId, useRef, useState, type ClipboardEvent, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { AvatarArt } from "../../design/contract/agents";
import { AVATAR_STYLES } from "../../design/contract/agents";
import { ART_STYLE_NAMES, AVATAR_TINTS, Avatar, Button, Dialog, Icon, Stack, Text, type AvatarSize } from "../../design/primitives";
import { START_CROP, ZOOM_MAX, ZOOM_MIN, canvasDraw, clampCrop, cropBox, cropToPng, loadPicture, sourceProblem, type Crop } from "./avatarImage";
import css from "./avatarField.module.css";

// The avatar picker of an agent (UX11-34, design agent-avatar): one of eight generated marks, a background (the name's
// own or one of six tints), or a picture. A picture is read in the browser, cropped to a square (zoom, drag or the arrow
// keys) and drawn again as a PNG: that PNG is all that goes to the PC (`bots avatar --file -`). The PC keeps a mark's style
// and tint only, so no custom colour is offered.

export interface AvatarValue {
  art: AvatarArt;
  /** The PNG as a `data:` address, or null: the mark is drawn. */
  picture: string | null;
}

const STYLES = Array.from({ length: AVATAR_STYLES }, (_, at) => at);
const TINTS = Array.from({ length: AVATAR_TINTS }, (_, at) => at);
const VIEW = 200;

interface Source {
  image: HTMLImageElement;
  url: string;
  name: string;
}

export interface AvatarChooserProps {
  name: string;
  value: AvatarValue;
  onChange: (value: AvatarValue) => void;
  disabled?: boolean | undefined;
}

/** The choices: marks, backgrounds and a picture; a chosen picture goes through the crop step first. */
export function AvatarChooser({ name, value, onChange, disabled }: AvatarChooserProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [source, setSource] = useState<Source | null>(null);
  const [crop, setCrop] = useState<Crop>(START_CROP);
  const [error, setError] = useState<string | null>(null);
  const drag = useRef<{ x: number; y: number; from: Crop } | null>(null);
  const shown = name || "Agent";
  const { art } = value;

  useEffect(() => () => (source ? URL.revokeObjectURL(source.url) : undefined), [source]);

  const choose = (file: File) => {
    const problem = sourceProblem(file);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    loadPicture(file).then(
      ({ image, url }) => {
        setCrop(START_CROP);
        setSource({ image, url, name: file.name || "pasted picture" });
      },
      (failure: unknown) => setError(failure instanceof Error ? failure.message : "This picture could not be read."),
    );
  };
  const onPaste = (event: ClipboardEvent) => {
    const pasted = Array.from(event.clipboardData.files)[0];
    if (pasted && !disabled) {
      event.preventDefault();
      choose(pasted);
    }
  };

  if (source) {
    const width = source.image.naturalWidth;
    const height = source.image.naturalHeight;
    const box = cropBox(width, height, crop);
    const scale = VIEW / Math.max(1, box.side);
    const move = (next: Crop) => setCrop(clampCrop(next));
    const room = (width - box.side) / 2 || 1;
    const roomY = (height - box.side) / 2 || 1;
    const onDown = (event: ReactPointerEvent<HTMLDivElement>) => {
      event.currentTarget.setPointerCapture?.(event.pointerId);
      drag.current = { x: event.clientX, y: event.clientY, from: crop };
    };
    const onMove = (event: ReactPointerEvent<HTMLDivElement>) => {
      const start = drag.current;
      if (start) {
        // Dragging the picture right shows more of its left: the centre moves the other way.
        move({ ...start.from, x: start.from.x - (event.clientX - start.x) / scale / room, y: start.from.y - (event.clientY - start.y) / scale / roomY });
      }
    };
    const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
      const by = event.shiftKey ? 0.4 : 0.1;
      const keys: Record<string, [number, number]> = { ArrowLeft: [-by, 0], ArrowRight: [by, 0], ArrowUp: [0, -by], ArrowDown: [0, by] };
      const delta = keys[event.key];
      if (delta) {
        event.preventDefault();
        move({ ...crop, x: crop.x + delta[0], y: crop.y + delta[1] });
      }
    };
    const save = () => {
      const png = cropToPng({ width, height }, crop, canvasDraw(source.image));
      if (png === null) {
        setError("This picture stays over 256 KiB as a PNG. Pick a simpler one.");
        return;
      }
      setError(null);
      onChange({ art, picture: png });
      setSource(null);
    };
    return (
      <div className={css.panel} role="group" aria-label="Crop the picture">
        <Text size="sm" tone="muted">
          {source.name}
        </Text>
        <div
          className={css.view}
          tabIndex={0}
          role="img"
          aria-label="The square that is kept. Drag the picture, or move it with the arrow keys."
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={() => (drag.current = null)}
          onPointerCancel={() => (drag.current = null)}
          onKeyDown={onKey}
        >
          <img className={css.image} src={source.url} alt="" draggable={false} style={{ width: width * scale, height: height * scale, left: -box.sx * scale, top: -box.sy * scale }} />
        </div>
        <label className={css.zoom}>
          <span>Zoom</span>
          <input type="range" min={ZOOM_MIN} max={ZOOM_MAX} step={0.1} value={crop.zoom} onChange={(event) => move({ ...crop, zoom: Number(event.target.value) })} />
        </label>
        {error ? (
          <div className={css.error} role="alert">
            <Icon name="alert" size={14} />
            <span>{error}</span>
          </div>
        ) : null}
        <Stack direction="row" gap={2}>
          <Button size="sm" label="Use this picture" icon="check" onPress={save} />
          <Button size="sm" variant="ghost" label="Cancel" onPress={() => setSource(null)} />
        </Stack>
      </div>
    );
  }

  return (
    <div className={css.panel} onPaste={onPaste}>
      <div className={css.section}>
        <div className={css.heading} id={`${id}-marks`}>
          Mark
        </div>
        <div className={css.choices} role="radiogroup" aria-labelledby={`${id}-marks`}>
          {STYLES.map((style) => (
            <button
              key={style}
              type="button"
              className={css.choice}
              role="radio"
              aria-checked={value.picture === null && art.style === style}
              aria-label={ART_STYLE_NAMES[style] ?? `Mark ${style + 1}`}
              title={ART_STYLE_NAMES[style]}
              disabled={disabled}
              onClick={() => onChange({ art: { ...art, style }, picture: null })}
            >
              <Avatar name={shown} size={32} art={{ ...art, style }} />
            </button>
          ))}
        </div>
      </div>
      <div className={css.section}>
        <div className={css.heading} id={`${id}-tints`}>
          Background
        </div>
        <div className={css.choices} role="radiogroup" aria-labelledby={`${id}-tints`}>
          <button type="button" className={css.choice} role="radio" aria-checked={art.tint === null} aria-label="Follow the name" title="Follow the name" disabled={disabled} onClick={() => onChange({ art: { ...art, tint: null }, picture: null })}>
            <Avatar name={shown} size={24} art={{ ...art, tint: null }} />
          </button>
          {TINTS.map((tint) => (
            <button key={tint} type="button" className={css.choice} role="radio" aria-checked={art.tint === tint} aria-label={`Tint ${tint + 1}`} title={`Tint ${tint + 1}`} disabled={disabled} onClick={() => onChange({ art: { ...art, tint }, picture: null })}>
              <Avatar name={shown} size={24} art={{ ...art, tint }} />
            </button>
          ))}
        </div>
      </div>
      <div className={css.section}>
        <div className={css.heading}>Picture</div>
        <Stack direction="row" gap={2} align="center" wrap>
          <Button size="sm" variant="secondary" icon="upload" label="Upload a picture" disabled={disabled} onPress={() => input.current?.click()} />
          <Text size="sm" tone="muted">
            or paste one here
          </Text>
        </Stack>
        <input
          ref={input}
          className={css.native}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/gif"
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
        <Text size="sm" tone="muted">
          It is cropped to a square here and kept as a PNG of at most 256 KiB.
        </Text>
        {error ? (
          <div className={css.error} role="alert">
            <Icon name="alert" size={14} />
            <span>{error}</span>
          </div>
        ) : null}
        {value.picture ? <Button size="sm" variant="link" label="Use the generated mark" disabled={disabled} onPress={() => onChange({ art, picture: null })} /> : null}
      </div>
    </div>
  );
}

export interface AvatarFieldProps {
  name: string;
  value: AvatarValue;
  size?: AvatarSize | undefined;
  /** "Change" beside the picture, as the page's header has it. */
  caption?: string | undefined;
  disabled?: boolean | undefined;
  /** Inside a form: the choices open under the picture and every pick is a change of the form. */
  onChange?: ((value: AvatarValue) => void) | undefined;
  /** On its own: the choices open in a dialog whose Save writes them; its refusal stays in the dialog. */
  onSave?: ((value: AvatarValue) => Promise<unknown>) | undefined;
}

/** The picture with a pencil; it opens the choices. */
export function AvatarField({ name, value, size = 56, caption, disabled, onChange, onSave }: AvatarFieldProps) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<AvatarValue>(value);
  const [saving, setSaving] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const label = `Change the avatar of ${name || "this agent"}`;
  const trigger = (
    <button type="button" className={css.trigger} aria-label={label} aria-expanded={open} disabled={disabled} onClick={() => {
      setDraft(value);
      setRefusal(null);
      setOpen((was) => !was);
    }}>
      <Avatar name={name || "Agent"} size={size} art={value.art} src={value.picture ?? undefined} />
      <span className={css.badge} data-size={size} aria-hidden="true">
        <Icon name="edit" size={14} />
      </span>
      {caption ? <span className={css.caption}>{caption}</span> : null}
    </button>
  );
  if (onSave === undefined) {
    return (
      <Stack gap={2}>
        {trigger}
        {open ? <AvatarChooser name={name} value={value} disabled={disabled} onChange={(next) => onChange?.(next)} /> : null}
      </Stack>
    );
  }
  const save = () => {
    setSaving(true);
    setRefusal(null);
    onSave(draft).then(
      () => {
        setSaving(false);
        setOpen(false);
      },
      (error: unknown) => {
        setSaving(false);
        setRefusal(error instanceof Error ? error.message : "The PC did not answer.");
      },
    );
  };
  return (
    <>
      {trigger}
      {open ? (
        <Dialog
          title={`Avatar of ${name}`}
          icon="user"
          onClose={() => setOpen(false)}
          dismissible={!saving}
          note={refusal ? <Text tone="danger">{refusal}</Text> : undefined}
          actions={
            <>
              <Button variant="ghost" label="Cancel" disabled={saving} onPress={() => setOpen(false)} />
              <Button label="Save" busy={saving} onPress={save} />
            </>
          }
        >
          <Stack gap={3}>
            <Stack direction="row" gap={3} align="center">
              <Avatar name={name || "Agent"} size={56} art={draft.art} src={draft.picture ?? undefined} />
              <Text tone="muted">{draft.picture ? "A picture" : `${ART_STYLE_NAMES[draft.art.style] ?? "Mark"} mark`}</Text>
            </Stack>
            <AvatarChooser name={name} value={draft} onChange={setDraft} disabled={saving} />
          </Stack>
        </Dialog>
      ) : null}
    </>
  );
}

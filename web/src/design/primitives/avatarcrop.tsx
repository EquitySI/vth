import { useId, useRef, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { Button } from "./controls";
import { Icon } from "./icons";
import { ZOOM_MAX, ZOOM_MIN, clampCrop, cropBox, type Crop } from "./avatarimage";
import css from "./avatarcrop.module.css";

// The crop step of the avatar picker (UX-05 A1): the chosen picture, a square frame that is dragged or moved with the arrow
// keys, a zoom slider, Save and Cancel. The frame is what is kept (`cropBox`).

export interface AvatarCropProps {
  /** The name of the chosen file. */
  name: string;
  /** The picture as an address the page may draw (`data:`), and its size in pixels. */
  src: string;
  width: number;
  height: number;
  value: Crop;
  onChange: (value: Crop) => void;
  onSave: () => void;
  onCancel: () => void;
  /** Why the picture cannot be kept, in words. */
  error?: string | null | undefined;
}

const STEP = 0.1;
/** The longer side of the picture as it is drawn, in pixels. */
const STAGE = 168;

const percent = (part: number, whole: number): string => `${(100 * part) / Math.max(1, whole)}%`;

export function AvatarCrop({ name, src, width, height, value, onChange, onSave, onCancel, error }: AvatarCropProps) {
  const id = useId();
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; from: Crop } | null>(null);
  const box = cropBox(width, height, value);
  const move = (x: number, y: number) => onChange(clampCrop({ ...value, x, y }));
  const onDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { x: event.clientX, y: event.clientY, from: value };
  };
  const onMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const start = drag.current;
    const shown = stage.current?.getBoundingClientRect();
    if (!start || !shown || shown.width === 0) {
      return;
    }
    // The frame's centre moves over what is left of the picture beside it, half of it each way.
    const scale = width / shown.width;
    const room = (width - box.side) / 2;
    const roomY = (height - box.side) / 2;
    move(room > 0 ? start.from.x + ((event.clientX - start.x) * scale) / room : 0, roomY > 0 ? start.from.y + ((event.clientY - start.y) * scale) / roomY : 0);
  };
  const onKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const by = event.shiftKey ? 0.4 : 0.1;
    const keys: Record<string, [number, number]> = { ArrowLeft: [-by, 0], ArrowRight: [by, 0], ArrowUp: [0, -by], ArrowDown: [0, by] };
    const delta = keys[event.key];
    if (delta) {
      event.preventDefault();
      move(value.x + delta[0], value.y + delta[1]);
    }
  };
  return (
    <div className={css.crop} role="group" aria-label="Crop the picture">
      <div className={css.file} translate="no">
        {name}
      </div>
      <div ref={stage} className={css.stage} style={{ aspectRatio: `${width} / ${height}`, width: STAGE * Math.min(1, width / height) }}>
        <img className={css.picture} src={src} alt="" draggable={false} />
        <button
          type="button"
          className={css.frame}
          aria-label="Crop frame. Drag it, or use the arrow keys."
          style={{ width: percent(box.side, width), height: percent(box.side, height), left: percent(box.sx, width), top: percent(box.sy, height) }}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={() => (drag.current = null)}
          onPointerCancel={() => (drag.current = null)}
          onKeyDown={onKey}
        />
      </div>
      <label className={css.zoom} htmlFor={`${id}-zoom`}>
        <span>Zoom</span>
        <input
          id={`${id}-zoom`}
          className={css.slider}
          type="range"
          min={ZOOM_MIN}
          max={ZOOM_MAX}
          step={STEP}
          value={value.zoom}
          aria-valuetext={`${value.zoom.toFixed(1)} times`}
          onChange={(event) => {
            onChange(clampCrop({ ...value, zoom: Number(event.target.value) }));
          }}
        />
      </label>
      {error ? (
        <div className={css.error} role="alert">
          <Icon name="alert" size={14} />
          <span>{error}</span>
        </div>
      ) : null}
      <div className={css.actions}>
        <Button variant="ghost" label="Cancel" onPress={onCancel} />
        <Button label="Save" onPress={onSave} />
      </div>
    </div>
  );
}

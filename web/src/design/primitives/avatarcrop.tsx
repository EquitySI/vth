import { useId, useRef, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { Button } from "./controls";
import { PictureMock } from "./avatarart";
import css from "./avatarcrop.module.css";

// The crop step of the avatar picker (UX-05 A1): the picture (a mock: no file is read, the name of the file decides what
// is drawn), a square frame that is dragged or moved with the arrow keys, a zoom slider, Save and Cancel.

export interface CropValue {
  zoom: number;
  x: number;
  y: number;
}

export interface AvatarCropProps {
  /** The name of the chosen file. */
  name: string;
  value: CropValue;
  onChange: (value: CropValue) => void;
  onSave: () => void;
  onCancel: () => void;
}

const ZOOM_MIN = 1;
const ZOOM_MAX = 3;
const STEP = 0.1;

const clamp = (value: number, low: number, high: number): number => Math.max(low, Math.min(high, value));

export function AvatarCrop({ name, value, onChange, onSave, onCancel }: AvatarCropProps) {
  const id = useId();
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; from: CropValue } | null>(null);
  // The frame is 1/zoom of the picture, so it can move over the rest of it by (1 - 1/zoom) of the width, each way.
  const room = 1 - 1 / value.zoom;
  const move = (x: number, y: number) => onChange({ ...value, x: clamp(x, -1, 1), y: clamp(y, -1, 1) });
  const onDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { x: event.clientX, y: event.clientY, from: value };
  };
  const onMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const start = drag.current;
    const box = stage.current?.getBoundingClientRect();
    if (!start || !box || room <= 0) {
      return;
    }
    const width = box.width * room;
    move(start.from.x + (event.clientX - start.x) / (width / 2), start.from.y + (event.clientY - start.y) / (width / 2));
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
  const size = `${100 / value.zoom}%`;
  return (
    <div className={css.crop} role="group" aria-label="Crop the picture">
      <div className={css.file} translate="no">
        {name}
      </div>
      <div ref={stage} className={css.stage}>
        <PictureMock name={name} />
        <button
          type="button"
          className={css.frame}
          aria-label="Crop frame. Drag it, or use the arrow keys."
          style={{
            width: size,
            height: size,
            left: `${50 + (value.x * room * 100) / 2 - 50 / value.zoom}%`,
            top: `${50 + (value.y * room * 100) / 2 - 50 / value.zoom}%`,
          }}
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
            const zoom = clamp(Number(event.target.value), ZOOM_MIN, ZOOM_MAX);
            const next = 1 - 1 / zoom;
            onChange({ zoom, x: next === 0 ? 0 : value.x, y: next === 0 ? 0 : value.y });
          }}
        />
      </label>
      <div className={css.actions}>
        <Button variant="ghost" label="Cancel" onPress={onCancel} />
        <Button label="Save" onPress={onSave} />
      </div>
    </div>
  );
}

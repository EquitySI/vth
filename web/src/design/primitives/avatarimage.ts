// The picture of an agent, made in the browser (UX11-34, design agent-avatar): the file the person chose or pasted is read here, cropped to a
// square and drawn again as a PNG, so the PC only ever gets a small PNG (`bots avatar --file -` takes at most 256 KiB, by
// its bytes). Nothing leaves the browser but that PNG, as base64 on standard input.

/** What `bots avatar --file -` keeps at most, in bytes. */
export const MAX_AVATAR_BYTES = 256 * 1024;

/** The most a chosen picture may weigh: 2 MB. The PNG made from it is small. */
export const MAX_SOURCE_BYTES = 2 * 1024 * 1024;

/** The sides the PNG is drawn at, largest first; a smaller one is tried when a picture is over the PC's limit. */
export const SIDES = [256, 192, 128, 96] as const;

export const ZOOM_MIN = 1;
export const ZOOM_MAX = 3;

/** How far the square is zoomed in, and where its centre sits from -1 to 1 on each side. */
export interface Crop {
  zoom: number;
  x: number;
  y: number;
}

export const START_CROP: Crop = { zoom: 1, x: 0, y: 0 };

const KINDS = ["image/png", "image/jpeg", "image/svg+xml", "image/webp", "image/gif"];

/** What is wrong with a file, in words, or null when it can be cropped. */
export function sourceProblem(file: { type: string; size: number }): string | null {
  if (!KINDS.includes(file.type)) {
    return "That file is not an image. Pick a PNG, a JPG or an SVG.";
  }
  if (file.size > MAX_SOURCE_BYTES) {
    return "That picture is over 2 MB. Pick a smaller one.";
  }
  return null;
}

const clamp = (value: number, low: number, high: number): number => Math.max(low, Math.min(high, value));

export function clampCrop(crop: Crop): Crop {
  return { zoom: clamp(crop.zoom, ZOOM_MIN, ZOOM_MAX), x: clamp(crop.x, -1, 1), y: clamp(crop.y, -1, 1) };
}

/** The square of the picture that is kept, in the picture's pixels: its side is the short side over the zoom, and it moves
 * over the rest of the picture with the centre. */
export function cropBox(width: number, height: number, crop: Crop): { sx: number; sy: number; side: number } {
  const { zoom, x, y } = clampCrop(crop);
  const side = Math.min(width, height) / zoom;
  const cx = width / 2 + (x * (width - side)) / 2;
  const cy = height / 2 + (y * (height - side)) / 2;
  return { sx: cx - side / 2, sy: cy - side / 2, side };
}

/** The bytes a base64 text stands for. */
export function base64Bytes(text: string): number {
  const padding = text.endsWith("==") ? 2 : text.endsWith("=") ? 1 : 0;
  return Math.floor((text.length * 3) / 4) - padding;
}

/** The base64 of a `data:` address. */
export const base64Of = (dataUrl: string): string => dataUrl.slice(dataUrl.indexOf(",") + 1);

export interface Drawable {
  width: number;
  height: number;
}

/** Draws the kept square at `side` pixels and answers the PNG as a `data:` address. */
export type Draw = (box: ReturnType<typeof cropBox>, side: number) => string;

/** The PNG of the kept square at the largest side that is within the PC's limit, or null when even the smallest is not. */
export function cropToPng(source: Drawable, crop: Crop, draw: Draw): string | null {
  const box = cropBox(source.width, source.height, crop);
  for (const side of SIDES) {
    const url = draw(box, Math.min(side, Math.max(1, Math.round(box.side))));
    if (url === "") {
      return null;
    }
    if (base64Bytes(base64Of(url)) <= MAX_AVATAR_BYTES) {
      return url;
    }
  }
  return null;
}

/** The canvas drawing of `cropToPng` for a loaded picture. */
export function canvasDraw(image: CanvasImageSource): Draw {
  return (box, side) => {
    const canvas = document.createElement("canvas");
    canvas.width = side;
    canvas.height = side;
    const context = canvas.getContext("2d");
    if (context === null) {
      return "";
    }
    context.imageSmoothingQuality = "high";
    context.drawImage(image, box.sx, box.sy, box.side, box.side, 0, 0, side, side);
    return canvas.toDataURL("image/png");
  };
}

/** Why a picture could not be read. */
export const UNREADABLE = "This picture could not be read. Pick another one.";

/** A picture the browser decoded: what the crop step shows and the canvas draws. */
export interface LoadedPicture {
  image: HTMLImageElement;
  src: string;
  width: number;
  height: number;
}

/** Reads a chosen file as a picture the canvas can draw. `onProgress` is told how much is read (0 to 1); `signal` stops it.
 * Rejects with words when the browser cannot decode it. */
export function loadPicture(file: Blob, onProgress: (part: number) => void, signal: AbortSignal): Promise<LoadedPicture> {
  return new Promise((resolve, reject) => {
    const refuse = () => reject(new Error(UNREADABLE));
    const reader = new FileReader();
    signal.addEventListener("abort", () => reader.abort(), { once: true });
    reader.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(event.loaded / event.total);
      }
    };
    reader.onerror = refuse;
    reader.onload = () => {
      onProgress(1);
      const src = String(reader.result);
      const image = new Image();
      image.onload = () => (image.naturalWidth > 0 && image.naturalHeight > 0 ? resolve({ image, src, width: image.naturalWidth, height: image.naturalHeight }) : refuse());
      image.onerror = refuse;
      image.src = src;
    };
    reader.readAsDataURL(file);
  });
}

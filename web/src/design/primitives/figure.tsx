import { useEffect, useRef, useState } from "react";
import { Button } from "./controls";
import { Dialog } from "./feedback";
import css from "./figure.module.css";
import { Icon } from "./icons";
import { ShotViewer } from "./shotviewer";

// A picture in a reply, as a figure with its caption. The box has the picture's own ratio from the first paint, so
// nothing moves when it arrives: loading is a shimmer in that box, failed is a framed note with the alt text and
// Retry, loaded opens a viewer on a press (closes on a press outside, on Close and on Escape). The alt text is never
// empty. The picture is always one of the app's own: `src` is a file of the build, never an address on a network.

export interface FigureImage {
  id: string;
  src: string;
  width: number;
  height: number;
  /** What the picture shows, in words. */
  alt: string;
  caption: string | null;
  /** Draw the picture in a state it is not in (the gallery): never loaded, or one that cannot load. */
  preview?: "loading" | "failed" | undefined;
}

export interface FigureProps {
  image: FigureImage;
  /** A press on the picture. */
  onOpen: () => void;
}

export function Figure({ image, onOpen }: FigureProps) {
  const [state, setState] = useState<"loading" | "loaded" | "failed">(image.preview === "failed" ? "failed" : "loading");
  const [attempt, setAttempt] = useState(0);
  const element = useRef<HTMLImageElement>(null);
  const forced = image.preview;
  const shown = forced ?? state;
  useEffect(() => {
    // A picture that is already in the cache has loaded before React listens.
    if (!forced && element.current?.complete && element.current.naturalWidth > 0) {
      setState("loaded");
    }
  }, [forced, attempt]);
  const ratio = `${image.width} / ${image.height}`;
  return (
    <figure className={css.figure}>
      {shown === "failed" ? (
        <div className={css.failed} style={{ aspectRatio: ratio }} role="group" aria-label={`Image could not load: ${image.alt}`}>
          <Icon name="image" size={20} />
          <strong className={css.failedTitle}>Image could not load</strong>
          <span className={css.alt} dir="auto">
            {image.alt}
          </span>
          <Button
            label="Retry"
            variant="secondary"
            size="sm"
            context={image.alt}
            onPress={() => {
              setState("loading");
              setAttempt(attempt + 1);
            }}
          />
        </div>
      ) : (
        <button type="button" className={css.frame} style={{ aspectRatio: ratio }} aria-label={`Open picture: ${image.alt}`} data-state={shown} disabled={shown !== "loaded"} onClick={onOpen}>
          {shown === "loading" ? <span className={css.shimmer} role="status" aria-label="Loading the picture" /> : null}
          {forced === "loading" ? null : (
            <img
              key={attempt}
              ref={element}
              className={css.picture}
              src={image.src}
              alt={image.alt}
              width={image.width}
              height={image.height}
              decoding="async"
              onLoad={() => setState("loaded")}
              onError={() => setState("failed")}
            />
          )}
        </button>
      )}
      {image.caption ? (
        <figcaption className={css.caption} dir="auto">
          {image.caption}
        </figcaption>
      ) : null}
    </figure>
  );
}

export interface FigureViewerProps {
  images: readonly FigureImage[];
  /** The picture shown first. */
  start: number;
  onClose: () => void;
}

/** The pictures of a reply at full size in a dialog: arrows move between them when there are several. */
export function FigureViewer({ images, start, onClose }: FigureViewerProps) {
  const [active, setActive] = useState(start);
  const shown = images[active] ?? images[0];
  if (!shown) {
    return null;
  }
  return (
    <Dialog title="Picture" icon="image" size="wide" onClose={onClose} actions={<Button label="Close" variant="secondary" onPress={onClose} />}>
      <ShotViewer
        label={`Pictures of the reply: ${shown.alt}`}
        items={images.map((item, at) => ({ id: item.id, alt: item.caption ?? item.alt, name: `Picture ${at + 1}` }))}
        active={active}
        onSelect={setActive}
        main={<img className={css.large} src={shown.src} alt={shown.alt} width={shown.width} height={shown.height} />}
        thumb={(item, at) => <img className={css.thumb} src={images[at]?.src ?? ""} alt="" width={128} height={72} data-id={item.id} />}
      />
    </Dialog>
  );
}

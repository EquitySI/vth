import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { readAsset } from "../../../api/plugins";
import { Icon } from "../../../design/primitives";
import css from "./cover.module.css";
import viewer from "./shotviewer.module.css";

// The pictures of a catalog item (PLG-30, the PLG-29 design). An image is only ever read from the core's asset route
// (`/api/v1/plugins/assets/<source>/<revision>/<path>`): the core serves a file the cached catalog lists, after its
// SHA-256 and size check, so no request leaves the origin. The page reads it with `X-Requested-By` (an `<img>` cannot
// send it, and without it a plain-http page on a LAN address is refused) and draws the bytes from a `blob:` address.
// The three states of a picture: loading (a quiet block), failed (the alt text and "Image unavailable") and shown.

export type CoverSize = "row" | "hero" | "shot";

/** Only an address of the asset route is drawn: anything else is no picture. */
export const isAssetUrl = (url: string): boolean => /^\/api\/v1\/plugins\/assets\/[^?#]+$/.test(url) && !url.includes("..");

export interface CoverProps {
  /** The asset route's address, or null when the item has no picture. */
  url: string | null;
  alt: string;
  size?: CoverSize | undefined;
}

type Shown = "loading" | "ok" | "failed";

/** The bytes of one asset address as a `blob:` address of this page, revoked when the address changes or the picture
 *  goes; null while it loads or when the read failed. */
function useAsset(url: string | null, onFail: () => void): string | null {
  const [src, setSrc] = useState<{ url: string; blob: string } | null>(null);
  const fail = useRef(onFail);
  fail.current = onFail;
  useEffect(() => {
    if (url === null || !isAssetUrl(url)) return undefined;
    const stop = new AbortController();
    let made: string | null = null;
    readAsset(url, stop.signal).then(
      (blob) => {
        if (stop.signal.aborted) return;
        made = URL.createObjectURL(blob);
        setSrc({ url, blob: made });
      },
      () => {
        if (!stop.signal.aborted) fail.current();
      },
    );
    return () => {
      stop.abort();
      if (made !== null) URL.revokeObjectURL(made);
    };
  }, [url]);
  return src !== null && src.url === url ? src.blob : null;
}

export type AssetState = { state: "loading" | "failed" } | { state: "ok"; src: string };

/** The bytes of many asset addresses, each read once however often the page shows it; the `blob:` addresses are revoked
 *  when the addresses change or the page goes. An address that is not of the asset route is not read: it failed. */
export function useAssets(urls: readonly string[]): ReadonlyMap<string, AssetState> {
  const key = [...new Set(urls)].join("\n");
  const [read, setRead] = useState<{ key: string; assets: ReadonlyMap<string, AssetState> }>({ key: "", assets: new Map() });
  useEffect(() => {
    const stop = new AbortController();
    const made: string[] = [];
    const set = (url: string, asset: AssetState) =>
      setRead((last) => ({ key, assets: new Map([...(last.key === key ? last.assets : []), [url, asset]]) }));
    setRead({ key, assets: new Map() });
    for (const url of key === "" ? [] : key.split("\n")) {
      (isAssetUrl(url) ? readAsset(url, stop.signal) : Promise.reject(new Error("not an asset"))).then(
        (blob) => {
          if (stop.signal.aborted) return;
          const src = URL.createObjectURL(blob);
          made.push(src);
          set(url, { state: "ok", src });
        },
        () => {
          if (!stop.signal.aborted) set(url, { state: "failed" });
        },
      );
    }
    return () => {
      stop.abort();
      for (const src of made) URL.revokeObjectURL(src);
    };
  }, [key]);
  return read.key === key ? read.assets : new Map();
}

export function Cover({ url, alt, size = "row" }: CoverProps) {
  const [state, setState] = useState<{ url: string | null; shown: Shown }>({ url, shown: "loading" });
  const shown = state.url === url ? state.shown : "loading";
  if (state.url !== url) {
    setState({ url, shown: "loading" });
  }
  const src = useAsset(url, () => setState({ url, shown: "failed" }));
  if (url === null || !isAssetUrl(url)) {
    return (
      <span className={css.cover} data-size={size} data-state="none" role="img" aria-label={alt || "No picture"}>
        <Icon name="puzzle" size={size === "hero" ? 32 : 20} />
      </span>
    );
  }
  if (shown === "failed") {
    return (
      <span className={css.cover} data-size={size} data-state="failed" role="img" aria-label={`${alt}. Image unavailable`}>
        <Icon name="alert" size={size === "row" ? 14 : 20} />
        {size === "shot" ? null : (
          <span className={css.failed} aria-hidden="true">
            <span className={css.reason}>Image unavailable</span>
            {size === "hero" && alt ? <span className={css.alt}>{alt}</span> : null}
          </span>
        )}
      </span>
    );
  }
  return (
    <span className={css.cover} data-size={size} data-state={shown} aria-busy={shown === "loading" || undefined}>
      {src === null ? null : (
        <img
          className={css.image}
          src={src}
          alt={alt}
          decoding="async"
          referrerPolicy="no-referrer"
          draggable={false}
          onLoad={() => setState({ url, shown: "ok" })}
          onError={() => setState({ url, shown: "failed" })}
        />
      )}
    </span>
  );
}

export interface ShotItem {
  id: string;
  /** What the picture shows, in words: the caption and the strip button's title. */
  alt: string;
  /** The strip button's short name: `Cover`, `Screenshot 2`. */
  name: string;
}

export interface ShotViewerProps {
  label: string;
  items: readonly ShotItem[];
  active: number;
  onSelect: (index: number) => void;
  main: ReactNode;
  thumb: (item: ShotItem, index: number) => ReactNode;
}

/** One main picture and a strip of small ones: a press or the arrow keys switch it, Home and End go to the ends. */
export function ShotViewer({ label, items, active, onSelect, main, thumb }: ShotViewerProps) {
  const prefix = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const move = (to: number) => {
    const index = Math.min(items.length - 1, Math.max(0, to));
    onSelect(index);
    buttons.current[index]?.focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const keys: Record<string, number> = { ArrowRight: index + 1, ArrowDown: index + 1, ArrowLeft: index - 1, ArrowUp: index - 1, Home: 0, End: items.length - 1 };
    const to = keys[event.key];
    if (to !== undefined) {
      event.preventDefault();
      move(to);
    }
  };
  const shown = items[active] ?? items[0];
  return (
    <figure className={viewer.viewer} aria-label={label}>
      <div id={`${prefix}-main`} role="tabpanel" aria-labelledby={`${prefix}-${shown?.id ?? ""}`} className={viewer.main}>
        {main}
      </div>
      <figcaption className={viewer.caption} aria-live="polite">
        <span className={viewer.count}>{`${active + 1} / ${items.length}`}</span>
        <span>{shown?.alt ?? ""}</span>
      </figcaption>
      {items.length > 1 ? (
        <div role="tablist" aria-label={`${label}: choose a picture`} aria-orientation="horizontal" className={viewer.strip}>
          {items.map((item, index) => (
            <button
              key={item.id}
              ref={(element) => {
                buttons.current[index] = element;
              }}
              id={`${prefix}-${item.id}`}
              type="button"
              role="tab"
              aria-selected={index === active}
              aria-controls={`${prefix}-main`}
              aria-label={item.name}
              title={item.alt}
              tabIndex={index === active ? 0 : -1}
              className={viewer.thumb}
              onClick={() => onSelect(index)}
              onKeyDown={(event) => onKeyDown(event, index)}
            >
              {thumb(item, index)}
            </button>
          ))}
        </div>
      ) : null}
    </figure>
  );
}

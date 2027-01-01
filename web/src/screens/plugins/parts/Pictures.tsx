import { useEffect, useRef, useState, type ReactNode } from "react";
import { readAsset, type CatalogItem } from "../../../api/plugins";
import { Cover as Tile, Icon } from "../../../design/primitives";
import css from "./cover.module.css";

export { ShotViewer, type ShotItem } from "../../../design/primitives";

// The pictures of a catalog item (PLG-30, the PLG-29 design). An image is only ever read from the core's asset route
// (`/api/v1/plugins/assets/<source>/<revision>/<path>`): the core serves a file the cached catalog lists, after its
// SHA-256 and size check, so no request leaves the origin. The page reads it with `X-Requested-By` (an `<img>` cannot
// send it, and without it a plain-http page on a LAN address is refused) and draws the bytes from a `blob:` address.
// The three states of a picture: loading (a quiet block), failed (the alt text and "Image unavailable") and shown.
// An entry without a picture is the design's tile (FINAL-77): its catalog icon on one of six tones.

export type CoverSize = "row" | "hero" | "shot";

/** Only an address of the asset route is drawn: anything else is no picture. */
export const isAssetUrl = (url: string): boolean => /^\/api\/v1\/plugins\/assets\/[^?#]+$/.test(url) && !url.includes("..");

/** Whether the entry has a picture that the page draws: a cover at an address of the asset route. */
export const hasPicture = (item: Pick<CatalogItem, "cover">): boolean => item.cover !== null && isAssetUrl(item.cover.url);

/** The tone of an entry, 0 to 5, from its id alone: the same on every page and after a restart. */
export const toneOf = (id: string): number => [...id].reduce((sum, letter) => sum + letter.charCodeAt(0), 0) % 6;

const altOf = (item: CatalogItem): string => item.cover?.alt || `The cover of ${item.title}`;

/** The tile of an entry without a picture. An icon that the app does not know is drawn as the puzzle. */
export function EntryTile({ item, size }: { item: CatalogItem; size: "tile" | "hero" }) {
  return <Tile tone={toneOf(item.id)} title={item.title} icon={item.icon ?? "puzzle"} alt={altOf(item)} size={size} />;
}

/** The picture of an entry in a list or a card: its own, or else its tile. */
export function EntryCover({ item }: { item: CatalogItem }) {
  return hasPicture(item) ? <Cover url={item.cover?.url ?? null} alt={altOf(item)} /> : <EntryTile item={item} size="tile" />;
}

/** The place of a row's picture. In a list that holds a picture every row keeps its width, so the titles stay in one line. */
export function PictureSlot({ pictured, children }: { pictured: boolean; children: ReactNode }) {
  return (
    <span className={css.slot} data-pictured={pictured || undefined}>
      {children}
    </span>
  );
}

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

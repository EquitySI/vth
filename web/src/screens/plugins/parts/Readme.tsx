import { useState, type ReactNode } from "react";
import type { CatalogEntryText, EntryPicture } from "../../../api/plugins";
import { Icon, Notice, Skeleton, Text } from "../../../design/primitives";
import { useT } from "../../../i18n";
import { ErrorNotice } from "../../overview/ErrorNotice";
import type { Resource } from "../../shared/resource";
import { useAssets, type AssetState } from "./Pictures";
import { plainText, README_LIMIT, type Block, type Inline, type ReadmeTree } from "./readme";
import css from "./readme.module.css";

// The README of a plugin as its page (FINAL-5112). `readme.ts` reads the text a stranger wrote; this file draws the tree:
// each word is a React text node and no HTML of the text reaches the page. A link has the one address the parser gave it.
// A picture is drawn only when `readme.pictures` of the server lists its file, from the address the server gave and through
// the asset route, as a `blob:` address of this page; the page never builds an address and takes none from the text.

/** The most pictures read: what the server lists, and on the desktop app each is one run of `vth plugins asset`. */
const PICTURES_MAX = 12;

type Assets = (file: string) => AssetState | null;

function Words({ nodes }: { nodes: readonly Inline[] }): ReactNode {
  return nodes.map((node, at) => {
    switch (node.kind) {
      case "text":
        return node.text;
      case "code":
        return (
          <code key={at} className={css.word}>
            {node.text}
          </code>
        );
      case "strong":
      case "em":
      case "del": {
        const Tag = node.kind;
        return (
          <Tag key={at}>
            <Words nodes={node.children} />
          </Tag>
        );
      }
      case "link":
        return (
          <a key={at} className={css.link} href={node.href} target="_blank" rel="noopener noreferrer" title={node.href}>
            <Words nodes={node.children} />
            <Icon name="external" size={14} />
          </a>
        );
      case "picture":
        return node.alt;
    }
  });
}

function Picture({ file, alt, asset }: { file: string | null; alt: string; asset: AssetState | null }) {
  const t = useT();
  const [broken, setBroken] = useState(false);
  if (file === null || asset === null) return <p className={css.note}>{`${t("Picture not shown")}${alt === "" ? "" : `: ${alt}`}`}</p>;
  const name = alt || file.slice(file.indexOf("/") + 1);
  const failed = broken || asset.state === "failed";
  return (
    <figure className={css.figure}>
      {failed ? (
        <span className={css.unavailable} role="img" aria-label={`${name}. ${t("Image unavailable")}`}>
          <Icon name="alert" size={20} />
          <span>{t("Image unavailable")}</span>
        </span>
      ) : asset.state === "ok" ? (
        <img className={css.image} src={asset.src} alt={name} decoding="async" referrerPolicy="no-referrer" draggable={false} onError={() => setBroken(true)} />
      ) : (
        <span className={css.loading} role="img" aria-label={name} aria-busy="true" />
      )}
      {alt === "" ? null : <figcaption className={css.caption}>{alt}</figcaption>}
    </figure>
  );
}

function Blocks({ blocks, assets }: { blocks: readonly Block[]; assets: Assets }): ReactNode {
  return blocks.map((block, at) => <OneBlock key={at} block={block} assets={assets} />);
}

function OneBlock({ block, assets }: { block: Block; assets: Assets }): ReactNode {
  const t = useT();
  switch (block.kind) {
    case "p":
      return (
        <p>
          <Words nodes={block.children} />
        </p>
      );
    case "heading": {
      const Tag = block.level === 2 ? "h2" : block.level === 3 ? "h3" : "h4";
      return (
        <Tag>
          <Words nodes={block.children} />
        </Tag>
      );
    }
    case "picture":
      return <Picture file={block.file} alt={block.alt} asset={block.file === null ? null : assets(block.file)} />;
    case "quote":
      return (
        <blockquote>
          <Blocks blocks={block.blocks} assets={assets} />
        </blockquote>
      );
    case "code":
      return (
        <pre role="group" aria-label={t("Code")} tabIndex={0}>
          <code>{block.text}</code>
        </pre>
      );
    case "rule":
      return <hr />;
    case "list": {
      const items = block.items.map((item, at) => {
        const [first] = item.blocks;
        return (
          <li key={at} data-task={item.done === null ? undefined : true}>
            {item.done === null ? null : <input type="checkbox" checked={item.done} disabled readOnly aria-label={first && "children" in first ? plainText(first.children).trim() : ""} />}
            <div>
              <Blocks blocks={item.blocks} assets={assets} />
            </div>
          </li>
        );
      });
      return block.ordered ? <ol start={block.start}>{items}</ol> : <ul>{items}</ul>;
    }
    case "table": {
      const { head, align, rows } = block;
      return (
        <div className={css.table} role="group" aria-label={t("Table")} tabIndex={0}>
          <table>
            <thead>
              <tr>
                {head.map((cell, at) => (
                  <th key={at} scope="col" data-align={align[at]}>
                    <Words nodes={cell} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, line) => (
                <tr key={line}>
                  {row.map((cell, at) => (
                    <td key={at} data-align={align[at]}>
                      <Words nodes={cell} />
                    </td>
                  ))}
                  {/* One empty cell for all that a short row lacks: filled one by one, 8 000 characters could ask for millions. */}
                  {row.length < head.length ? <td colSpan={head.length - row.length} /> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }
  }
}

/** The files of `assets/` that the tree shows where the author put them. */
export function placedFiles(blocks: readonly Block[]): Set<string> {
  const files = new Set<string>();
  const visit = (block: Block) => {
    if (block.kind === "picture" && block.file !== null) files.add(block.file);
    else if (block.kind === "quote") block.blocks.forEach(visit);
    else if (block.kind === "list") block.items.forEach((item) => item.blocks.forEach(visit));
  };
  blocks.forEach(visit);
  return files;
}

/** The pictures the tree shows, each once: a README that places one file many times reads it once. */
export function placedPictures(tree: ReadmeTree, pictures: readonly EntryPicture[]): EntryPicture[] {
  const placed = placedFiles(tree.blocks);
  return pictures.slice(0, PICTURES_MAX).filter((picture) => placed.has(picture.file));
}

function Tree({ tree, cut, pictures }: { tree: ReadmeTree; cut: boolean; pictures: readonly EntryPicture[] }) {
  const shown = placedPictures(tree, pictures);
  const read = useAssets(shown.map((picture) => picture.url));
  const assets: Assets = (file) => {
    const url = shown.find((picture) => picture.file === file)?.url;
    return url === undefined ? null : (read.get(url) ?? { state: "loading" });
  };
  return (
    <>
      <div className={css.body} lang="en" dir="auto" translate="no">
        <Blocks blocks={tree.blocks} assets={assets} />
      </div>
      {tree.html ? <p className={css.note}>HTML in this README is not shown.</p> : null}
      {cut || tree.cut ? <p className={css.note}>{`Shown up to ${README_LIMIT.toLocaleString("en-US")} characters; the rest is cut.`}</p> : null}
    </>
  );
}

export interface ReadmeProps {
  entry: Resource<CatalogEntryText>;
  /** What `parseReadme` read of the entry's text; null when it has none. */
  tree: ReadmeTree | null;
  /** The version the page shows. */
  version: string;
}

/** The README region in every state. An entry of a version 1 catalog has a description in its place. */
export function Readme({ entry, tree, version }: ReadmeProps) {
  const { data, error } = entry.state;
  const readme = data?.readme ?? null;
  const described = data !== null && readme === null;
  const again = { label: "Retry", onPress: entry.retry };
  return (
    <section className={css.region} aria-label={described ? "Description" : "README"}>
      {data === null ? (
        error ? (
          <ErrorNotice tone="warning" title="The README did not load" error={{ ...error, retryable: true }} onRetry={entry.retry} retryLabel="Retry" />
        ) : (
          <Skeleton label="Loading the README" shape="text" rows={3} />
        )
      ) : readme?.state === "offline" ? (
        <Notice tone="warning" title="Offline" action={again}>
          This PC has no copy of this README and cannot read it now.
        </Notice>
      ) : tree === null || readme?.state === "missing" ? (
        <Text tone="muted">{described ? "The author wrote no description." : "The author wrote no README."}</Text>
      ) : (
        <>
          {readme && readme.version !== null && readme.version !== version ? <p className={css.note}>{`This is the README of version ${readme.version}, which this PC has.`}</p> : null}
          <Tree tree={tree} cut={readme?.cut ?? false} pictures={readme?.pictures ?? []} />
        </>
      )}
    </section>
  );
}

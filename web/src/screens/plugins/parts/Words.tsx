import { Fragment } from "react";
import { Button, Heading, Icon, Stack, Text } from "../../../design/primitives";
import link from "./extlink.module.css";
import { Cover, isAssetUrl } from "./Pictures";
import css from "./plaintext.module.css";

// Text an author wrote (PLG-30, the PLG-29 design). A changelog is drawn as one React text node and nothing else, so
// `<script>` shows as the characters it is. A description is markdown (FINAL-04): headings, paragraphs, lists, quotes,
// code, bold, italics, https links and pictures of the entry, and only these. Every word is a React text node, so an
// HTML tag, a script or an entity stays the characters it is; a link opens only an https address; a picture is drawn
// only from the core's asset route. A support address becomes a link only when it is https.

export interface PlainTextProps {
  label: string;
  text: string;
  /** The most characters shown (the entry file's own limit). */
  limit: number;
  lines?: number | undefined;
  expanded: boolean;
  onToggle: () => void;
}

export const COLLAPSED_LINES = 8;

export const isLongText = (text: string, lines = COLLAPSED_LINES): boolean => text.split("\n").length > lines || text.length > lines * 90;

export function PlainText({ label, text, limit, lines = COLLAPSED_LINES, expanded, onToggle }: PlainTextProps) {
  const cut = text.length > limit;
  const shown = cut ? text.slice(0, limit) : text;
  const long = isLongText(shown, lines);
  return (
    <div className={css.block}>
      <div
        className={css.text}
        lang="en"
        dir="auto"
        translate="no"
        aria-label={label}
        role="group"
        data-clamped={long && !expanded ? true : undefined}
        style={long && !expanded ? { WebkitLineClamp: lines } : undefined}
      >
        {shown}
      </div>
      {cut ? <p className={css.note}>{`Shown up to ${limit.toLocaleString("en-US")} characters; the rest is cut.`}</p> : null}
      {long ? (
        <div className={css.more}>
          <Button variant="link" size="sm" icon={expanded ? "chevronUp" : "chevronDown"} label={expanded ? "Show less" : "Show more"} context={label} onPress={onToggle} />
          <span className={css.size}>{`${shown.length.toLocaleString("en-US")} of ${limit.toLocaleString("en-US")} characters`}</span>
        </div>
      ) : null}
    </div>
  );
}

/** An address a link may open: https, a host and an optional path, no spaces. */
export const isHttps = (address: string): boolean => /^https:\/\/[^\s/?#]+([/?#]\S*)?$/.test(address);

export function ExtLink({ address, label, text }: { address: string; label: string; text?: string | undefined }) {
  const shown = text ?? address.replace(/^https:\/\//, "");
  if (!isHttps(address)) {
    return (
      <span className={link.plain} translate="no" dir="ltr">
        {address}
      </span>
    );
  }
  return (
    <a className={link.link} href={address} target="_blank" rel="noopener noreferrer" aria-label={`${label}: ${shown} (opens in a new tab)`} translate="no" dir="ltr">
      <span>{shown}</span>
      <Icon name="external" size={14} />
    </a>
  );
}

/** An address shown as the text it is, never a link and never translated: the repository the catalog is read from. */
export function Address({ address }: { address: string }) {
  return (
    <span className={link.plain} translate="no" dir="ltr">
      {address}
    </span>
  );
}

// ---- markdown ----

export type MdSpan = { kind: "text" | "code" | "strong" | "em"; text: string } | { kind: "link"; text: string; address: string };

export type MdBlock =
  | { kind: "p" | "quote"; spans: MdSpan[] }
  | { kind: "heading"; level: 1 | 2 | 3; spans: MdSpan[] }
  | { kind: "ul" | "ol"; items: MdSpan[][]; start: number }
  | { kind: "code"; text: string }
  | { kind: "image"; target: string; alt: string };

const INLINE = /!?\[([^\]]*)\]\(<?([^)\s>]+)>?\)|`([^`]+)`|\*\*([^*]+)\*\*|(?<![\w*])[*_]([^*_\s][^*_]*)[*_](?![\w*])/g;
const HEADING = /^(#{1,6})\s+(.+?)\s*#*\s*$/;
const IMAGE = /^\s*!\[([^\]]*)\]\(<?([^)\s>]+)>?(?:\s+"[^"]*")?\)\s*$/;
const QUOTE = /^\s*>\s?(.*)$/;
const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBER = /^\s*(\d{1,9})[.)]\s+(.*)$/;
const FENCE = /^\s*(```|~~~)/;

/** The words of one line: a link is kept only to an https address (else its words stay), an inline picture is its alt
 *  text. Nothing else is read: no HTML, no entity, no autolink. */
export function mdSpans(text: string): MdSpan[] {
  const spans: MdSpan[] = [];
  let plain = "";
  let from = 0;
  const flush = () => {
    if (plain !== "") {
      spans.push({ kind: "text", text: plain });
      plain = "";
    }
  };
  for (const found of text.matchAll(INLINE)) {
    const [whole, label, address, code, strong, em] = found;
    plain += text.slice(from, found.index);
    from = found.index + whole.length;
    if (label !== undefined && address !== undefined) {
      if (whole.startsWith("!")) {
        plain += label;
      } else if (isHttps(address)) {
        flush();
        spans.push({ kind: "link", text: label || address, address });
      } else {
        plain += label;
      }
      continue;
    }
    flush();
    spans.push(code !== undefined ? { kind: "code", text: code } : strong !== undefined ? { kind: "strong", text: strong } : { kind: "em", text: em ?? "" });
  }
  plain += text.slice(from);
  flush();
  return spans;
}

/** The blocks of a markdown text, in order. A line that is no other block is a paragraph; lines that follow one another
 *  are one paragraph. */
export function parseMarkdown(text: string): MdBlock[] {
  const lines = text.replaceAll("\r\n", "\n").split("\n");
  const blocks: MdBlock[] = [];
  let at = 0;
  const line = (index: number) => lines[index] ?? "";
  const isOther = (index: number) =>
    line(index).trim() === "" || FENCE.test(line(index)) || HEADING.test(line(index)) || IMAGE.test(line(index)) || QUOTE.test(line(index)) || BULLET.test(line(index)) || NUMBER.test(line(index));
  while (at < lines.length) {
    const current = line(at);
    if (current.trim() === "") {
      at += 1;
      continue;
    }
    if (FENCE.test(current)) {
      const body: string[] = [];
      at += 1;
      while (at < lines.length && !FENCE.test(line(at))) {
        body.push(line(at));
        at += 1;
      }
      at += 1;
      blocks.push({ kind: "code", text: body.join("\n") });
      continue;
    }
    const heading = HEADING.exec(current);
    if (heading) {
      blocks.push({ kind: "heading", level: Math.min(3, (heading[1] ?? "#").length) as 1 | 2 | 3, spans: mdSpans(heading[2] ?? "") });
      at += 1;
      continue;
    }
    const image = IMAGE.exec(current);
    if (image) {
      blocks.push({ kind: "image", alt: (image[1] ?? "").trim(), target: image[2] ?? "" });
      at += 1;
      continue;
    }
    if (QUOTE.test(current)) {
      const quoted: string[] = [];
      while (at < lines.length && QUOTE.test(line(at))) {
        quoted.push((QUOTE.exec(line(at))?.[1] ?? "").trim());
        at += 1;
      }
      blocks.push({ kind: "quote", spans: mdSpans(quoted.join(" ").trim()) });
      continue;
    }
    const number = NUMBER.exec(current);
    if (BULLET.test(current) || number) {
      const pattern = number ? NUMBER : BULLET;
      const items: MdSpan[][] = [];
      while (at < lines.length && pattern.test(line(at))) {
        const found = pattern.exec(line(at));
        items.push(mdSpans((number ? found?.[2] : found?.[1]) ?? ""));
        at += 1;
      }
      blocks.push({ kind: number ? "ol" : "ul", items, start: number ? Number(number[1]) : 1 });
      continue;
    }
    const words: string[] = [current.trim()];
    at += 1;
    while (at < lines.length && !isOther(at)) {
      words.push(line(at).trim());
      at += 1;
    }
    blocks.push({ kind: "p", spans: mdSpans(words.join(" ")) });
  }
  return blocks;
}

/** A picture of a description: the asset route's address of its target, or null when it names none (a remote address,
 *  a path outside the entry's `assets/`). */
export type PictureOf = (target: string) => string | null;

function Spans({ spans, label }: { spans: readonly MdSpan[]; label: string }) {
  return (
    <>
      {spans.map((span, at) => {
        switch (span.kind) {
          case "link":
            return <ExtLink key={at} address={span.address} label={label} text={span.text} />;
          case "code":
            return (
              <code key={at} translate="no">
                {span.text}
              </code>
            );
          case "strong":
            return <strong key={at}>{span.text}</strong>;
          case "em":
            return <em key={at}>{span.text}</em>;
          case "text":
            return <Fragment key={at}>{span.text}</Fragment>;
        }
      })}
    </>
  );
}

function MdBlockView({ block, label, pictureOf }: { block: MdBlock; label: string; pictureOf: PictureOf }) {
  switch (block.kind) {
    case "p":
      return (
        <Text>
          <Spans spans={block.spans} label={label} />
        </Text>
      );
    case "heading":
      return (
        <Heading level={3}>
          <Spans spans={block.spans} label={label} />
        </Heading>
      );
    case "quote":
      return (
        <blockquote style={{ margin: 0, paddingInlineStart: "var(--space-3)", borderInlineStart: "2px solid var(--color-border-default)" }}>
          <Text tone="muted">
            <Spans spans={block.spans} label={label} />
          </Text>
        </blockquote>
      );
    case "ul":
    case "ol": {
      const items = block.items.map((item, at) => (
        <li key={at}>
          <Text>
            <Spans spans={item} label={label} />
          </Text>
        </li>
      ));
      const style = { margin: 0, paddingInlineStart: "var(--space-5)", listStyle: block.kind === "ol" ? "decimal" : "disc" } as const;
      return block.kind === "ol" ? (
        <ol style={style} start={block.start}>
          {items}
        </ol>
      ) : (
        <ul style={style}>{items}</ul>
      );
    }
    case "code":
      return (
        <pre className={css.text} style={{ margin: 0, fontFamily: "var(--font-family-mono)" }} translate="no">
          <code>{block.text}</code>
        </pre>
      );
    case "image": {
      const url = pictureOf(block.target);
      const alt = block.alt || "A picture of the description";
      return url === null ? (
        <Text tone="muted" size="sm">{`Picture not shown: ${alt}`}</Text>
      ) : (
        <Cover url={url} alt={alt} size="hero" />
      );
    }
  }
}

/** How many blocks a long description shows before Show more. */
export const COLLAPSED_BLOCKS = 6;

export interface MarkdownTextProps {
  label: string;
  text: string;
  /** The most characters read (the entry file's own limit); the rest is cut and said so. */
  limit: number;
  pictureOf: PictureOf;
  expanded: boolean;
  onToggle: () => void;
}

/** A description in markdown, drawn with no HTML: see the top of this file. */
export function MarkdownText({ label, text, limit, pictureOf, expanded, onToggle }: MarkdownTextProps) {
  const cut = text.length > limit;
  const blocks = parseMarkdown(cut ? text.slice(0, limit) : text);
  const long = blocks.length > COLLAPSED_BLOCKS;
  const shown = long && !expanded ? blocks.slice(0, COLLAPSED_BLOCKS) : blocks;
  return (
    <div className={css.block}>
      <div lang="en" dir="auto" translate="no" aria-label={label} role="group">
        <Stack gap={2}>
          {shown.map((block, at) => (
            <MdBlockView key={at} block={block} label={label} pictureOf={pictureOf} />
          ))}
        </Stack>
      </div>
      {cut ? <p className={css.note}>{`Shown up to ${limit.toLocaleString("en-US")} characters; the rest is cut.`}</p> : null}
      {long ? (
        <div className={css.more}>
          <Button variant="link" size="sm" icon={expanded ? "chevronUp" : "chevronDown"} label={expanded ? "Show less" : "Show more"} context={label} onPress={onToggle} />
        </div>
      ) : null}
    </div>
  );
}

/** The asset route's address of a description picture: `assets/<file>` of the entry, beside the pictures the entry
 *  text lists (they share the entry's folder at the catalog's revision), or an address of the route itself. */
export function pictureResolver(listed: readonly string[]): PictureOf {
  const base = listed.map((url) => url.slice(0, url.lastIndexOf("/assets/") + 1)).find((prefix) => prefix !== "") ?? null;
  return (target) => {
    if (isAssetUrl(target)) {
      return target;
    }
    const file = /^(?:\.\/)?(assets\/[A-Za-z0-9._-]+(?:\/[A-Za-z0-9._-]+)*)$/.exec(target)?.[1] ?? null;
    if (file === null || file.split("/").includes("..") || base === null) {
      return null;
    }
    return `${base}${file}`;
  };
}

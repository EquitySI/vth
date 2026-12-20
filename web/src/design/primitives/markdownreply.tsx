import { useId, useMemo, useState, type MouseEvent } from "react";
import { CopyButton } from "./chat";
import { ChartBlock } from "./chartblock";
import { Figure, FigureViewer, type FigureImage } from "./figure";
import { Icon, type IconName } from "./icons";
import css from "./markdownreply.module.css";
import { MarkdownTable } from "./markdowntable";
import { pageOf, parseReply, type Block, type Span } from "./richparse";

// An agent's reply as the chat draws it, whatever it carries: headings, paragraphs, lists, tables (compact, a long one
// collapsed), fenced code with Copy, quotes, pictures of the app, charts and links to pages of the app. It draws
// only what `richparse` allows: no HTML, no script, no address on a network. A link to a page of the app goes there and the
// chat stays where it is; any other address is only text. A reply drawn with no list of pictures (the chat, until it can
// fetch an agent's pictures) says "Picture not available" with the alt text in place of each picture.

/** A plain press of a link goes through the app's router; a press with a modifier keeps the browser's own. */
export function openInApp(address: string, onOpen: ((address: string) => void) | undefined) {
  return onOpen
    ? (event: MouseEvent) => {
        if (event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
          event.preventDefault();
          onOpen(address);
        }
      }
    : undefined;
}

/** A picture a reply may draw: the app's own file, under the id the text names (`![alt](img:drawdown_mom_demo)`). */
export interface ReplyPicture {
  id: string;
  src: string;
  width: number;
  height: number;
  preview?: "loading" | "failed" | undefined;
}

/** What a reply is drawn already doing (the gallery): a table opened, a picture at full size, a link pointed at. */
export interface ReplyView {
  expandTables?: boolean | undefined;
  viewer?: string | undefined;
  hover?: string | undefined;
  chartAsTable?: boolean | undefined;
}

// A box that scrolls sideways takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

type Open = ((address: string) => void) | undefined;

const PAGE_ICON: Record<string, IconName> = {
  alphas: "flask",
  runs: "runs",
  datasets: "database",
  strategies: "layers",
  agents: "bot",
  bots: "bot",
  chat: "message",
  optimize: "optimize",
  profiles: "sliders",
  paper: "paper",
};

/** A link to a page of the app: a small icon before the words, and the address shown under it on hover and focus. */
function PageLink({ text, address, onOpen, hover }: { text: string; address: string; onOpen: Open; hover: boolean }) {
  const tip = useId();
  const page = pageOf(address) ?? "";
  return (
    <span className={css.linkWrap} data-hover={hover || undefined}>
      <a className={css.link} href={address} title={address} aria-describedby={tip} onClick={openInApp(address, onOpen)}>
        <Icon name={PAGE_ICON[page] ?? "link"} size={14} />
        <span>{text}</span>
      </a>
      <span id={tip} role="tooltip" className={css.tip} dir="ltr">
        {address}
      </span>
    </span>
  );
}

function Spans({ spans, onOpen, hover }: { spans: readonly Span[]; onOpen: Open; hover: string | undefined }) {
  return (
    <>
      {spans.map((span, at) => {
        switch (span.kind) {
          case "link":
            return <PageLink key={at} text={span.text} address={span.address} onOpen={onOpen} hover={hover === span.address} />;
          case "code":
            return (
              <code key={at} className={css.code}>
                {span.text}
              </code>
            );
          case "strong":
            return <strong key={at}>{span.text}</strong>;
          case "text":
            return <span key={at}>{span.text}</span>;
        }
      })}
    </>
  );
}

const SHOWN_LINKS = 4;

/** "Open: rev_demo - carry_demo": the links of a group in one line; past four the rest wait behind "+3 more". */
function LinkRow({ label, links, onOpen, hover }: { label: string; links: readonly { text: string; address: string }[]; onOpen: Open; hover: string | undefined }) {
  const [all, setAll] = useState(false);
  const shown = all ? links : links.slice(0, SHOWN_LINKS);
  const rest = links.length - shown.length;
  return (
    <div className={css.linkRow} role="group" aria-label={`${label}: ${links.length} links`}>
      <span className={css.linkLabel}>{`${label}:`}</span>
      {shown.map((link) => (
        <PageLink key={link.address} text={link.text} address={link.address} onOpen={onOpen} hover={hover === link.address} />
      ))}
      {links.length > SHOWN_LINKS ? (
        <button type="button" className={css.moreLinks} aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `+${rest} more`}
        </button>
      ) : null}
    </div>
  );
}

interface Context {
  onOpen: Open;
  view: ReplyView;
  /** Null: the reply was given no pictures at all. */
  pictures: ReadonlyMap<string, ReplyPicture> | null;
  figures: readonly FigureImage[];
  open: (id: string) => void;
}

const MISSING: ReplyPicture = { id: "", src: "", width: 16, height: 9, preview: "failed" };

function BlockView({ block, at, ctx }: { block: Block; at: number; ctx: Context }) {
  const { onOpen, view } = ctx;
  switch (block.kind) {
    case "p":
      return (
        <p className={css.paragraph} dir="auto">
          <Spans spans={block.spans} onOpen={onOpen} hover={view.hover} />
        </p>
      );
    case "heading":
      return (
        <p className={css.heading} data-level={block.level} role="heading" aria-level={block.level + 2} dir="auto">
          <Spans spans={block.spans} onOpen={onOpen} hover={view.hover} />
        </p>
      );
    case "quote":
      return (
        <blockquote className={css.quote} dir="auto">
          <Spans spans={block.spans} onOpen={onOpen} hover={view.hover} />
        </blockquote>
      );
    case "ul":
    case "ol": {
      const items = block.items.map((item, index) => (
        <li key={index} dir="auto">
          <Spans spans={item} onOpen={onOpen} hover={view.hover} />
        </li>
      ));
      return block.kind === "ol" ? (
        <ol className={css.list} start={block.start}>
          {items}
        </ol>
      ) : (
        <ul className={css.list}>{items}</ul>
      );
    }
    case "table":
      return (
        <MarkdownTable
          head={block.head}
          rows={block.rows}
          numeric={block.numeric}
          expanded={view.expandTables}
          cell={(spans) => <Spans spans={spans} onOpen={onOpen} hover={undefined} />}
        />
      );
    case "code":
      return (
        <div className={css.codeBox}>
          <div className={css.codeHead}>
            <span className={css.lang} translate="no">
              {block.lang ?? "text"}
            </span>
            <CopyButton text={block.text} label="Copy code" />
          </div>
          <div className={css.codeScroll} role="group" aria-label={block.lang ? `Code, ${block.lang}` : "Code"} {...scrollable}>
            <pre className={css.pre}>
              <code>{block.text}</code>
            </pre>
          </div>
        </div>
      );
    case "image": {
      if (ctx.pictures === null) {
        return (
          <p className={css.quote} role="note" aria-label={`Picture not available: ${block.alt}`} dir="auto">
            <strong>Picture not available</strong>
            <span>{` · ${block.caption ?? block.alt}`}</span>
          </p>
        );
      }
      const picture = ctx.pictures.get(block.id) ?? { ...MISSING, id: block.id };
      const image: FigureImage = { ...picture, alt: block.alt, caption: block.caption };
      return <Figure key={`${at}-${block.id}`} image={image} onOpen={() => ctx.open(block.id)} />;
    }
    case "chart":
      return <ChartBlock chart={block.chart} asTable={view.chartAsTable} />;
    case "links":
      return <LinkRow label={block.label} links={block.links} onOpen={onOpen} hover={view.hover} />;
  }
}

export interface MarkdownReplyProps {
  text: string;
  /** Go to a page of the app that a link names. */
  onOpen?: Open;
  /** The pictures the text may name; one it names that is not here could not load. Left out, no picture is available. */
  pictures?: readonly ReplyPicture[] | undefined;
  view?: ReplyView | undefined;
  /** Greyed: the part of a reply that was written before it stopped. */
  muted?: boolean | undefined;
}

export function MarkdownReply({ text, onOpen, pictures, view = {}, muted }: MarkdownReplyProps) {
  const blocks = useMemo(() => parseReply(text), [text]);
  const byId = useMemo(() => new Map((pictures ?? []).map((picture) => [picture.id, picture])), [pictures]);
  // The pictures the text names, in the order it names them: the viewer steps through these.
  const figures = useMemo(
    () =>
      blocks.flatMap((block) => {
        const picture = block.kind === "image" ? byId.get(block.id) : undefined;
        return block.kind === "image" && picture ? [{ ...picture, alt: block.alt, caption: block.caption } as FigureImage] : [];
      }),
    [blocks, byId],
  );
  const first = view.viewer === undefined ? -1 : figures.findIndex((figure) => figure.id === view.viewer);
  const [viewing, setViewing] = useState<number | null>(first >= 0 ? first : null);
  const ctx: Context = {
    onOpen,
    view,
    pictures: pictures === undefined ? null : byId,
    figures,
    open: (id) => {
      const at = figures.findIndex((figure) => figure.id === id);
      setViewing(at >= 0 ? at : null);
    },
  };
  return (
    <div className={css.rich} data-muted={muted || undefined} translate="no">
      {blocks.map((block, at) => (
        <BlockView key={at} block={block} at={at} ctx={ctx} />
      ))}
      {viewing !== null ? <FigureViewer images={figures} start={viewing} onClose={() => setViewing(null)} /> : null}
    </div>
  );
}

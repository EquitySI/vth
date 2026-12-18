import type { MouseEvent } from "react";
import { parseReply, type Block, type Span } from "./richparse";
import css from "./richtext.module.css";

// A bot's reply as the app draws it: plain full-width text with its lists, small tables, code and links to pages.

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

// A box that scrolls sideways takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

function Spans({ spans, onOpen }: { spans: Span[]; onOpen: ((address: string) => void) | undefined }) {
  return (
    <>
      {spans.map((span, at) => {
        switch (span.kind) {
          case "link":
            return (
              <a key={at} className={css.link} href={span.address} onClick={openInApp(span.address, onOpen)}>
                {span.text}
              </a>
            );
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

function BlockView({ block, onOpen }: { block: Block; onOpen: ((address: string) => void) | undefined }) {
  switch (block.kind) {
    case "p":
      return (
        <p className={css.paragraph} dir="auto">
          <Spans spans={block.spans} onOpen={onOpen} />
        </p>
      );
    case "ul":
    case "ol": {
      const items = block.items.map((item, at) => (
        <li key={at} dir="auto">
          <Spans spans={item} onOpen={onOpen} />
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
        <div className={css.tableBox} role="group" aria-label={`Table: ${block.head.join(", ")}`} {...scrollable}>
          <table className={css.table}>
            <thead>
              <tr>
                {block.head.map((cell, column) => (
                  <th key={column} scope="col" data-numeric={block.numeric[column] || undefined}>
                    {cell}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, at) => (
                <tr key={at}>
                  {row.map((cell, column) => (
                    <td key={column} data-numeric={block.numeric[column] || undefined}>
                      <Spans spans={cell} onOpen={onOpen} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "code":
      return (
        <div className={css.blockBox} role="group" aria-label="Code" {...scrollable}>
          <pre className={css.block}>
            <code>{block.text}</code>
          </pre>
        </div>
      );
    // The blocks the parser reads since the design's Markdown reply: drawn as plain text until the chat takes
    // MarkdownReply over (its own package); a picture or a chart is named by its words.
    case "heading":
      return (
        <p className={css.paragraph} dir="auto">
          <strong>
            <Spans spans={block.spans} onOpen={onOpen} />
          </strong>
        </p>
      );
    case "quote":
      return (
        <p className={css.paragraph} dir="auto">
          <Spans spans={block.spans} onOpen={onOpen} />
        </p>
      );
    case "image":
      return <p className={css.paragraph}>{block.caption ?? block.alt}</p>;
    case "chart":
      return <p className={css.paragraph}>{block.chart.title}</p>;
    case "links":
      return (
        <p className={css.paragraph} dir="auto">
          <Spans spans={[{ kind: "text", text: `${block.label}: ` }, ...block.links.map((link) => ({ kind: "link" as const, ...link }))]} onOpen={onOpen} />
        </p>
      );
  }
}

export interface RichTextProps {
  text: string;
  /** Go to a page of the app that a link names. */
  onOpen?: ((address: string) => void) | undefined;
  /** Greyed: the part of a reply that was written before it stopped. */
  muted?: boolean | undefined;
}

export function RichText({ text, onOpen, muted }: RichTextProps) {
  return (
    <div className={css.rich} data-muted={muted || undefined} translate="no">
      {parseReply(text).map((block, at) => (
        <BlockView key={at} block={block} onOpen={onOpen} />
      ))}
    </div>
  );
}

import { memo, useMemo, useState } from "react";
import { ScrollView, Text as NativeText, View, type TextStyle } from "react-native";
import { borderWidth, lineHeight, radius, space } from "../tokens/tokens";
import { ChartBlock } from "./chartblock";
import { CopyButton } from "./chat";
import { Button } from "./controls";
import { Figure } from "./figure";
import { MarkdownTable } from "./markdowntable";
import { Quote } from "./quote";
import { firstBlocks, openInApp, type Block, type Span } from "./richparse";
import { MONO, TABULAR, size as scale, useColors, weight as weights } from "./theme";

// An agent's reply as the chat draws it: headings, paragraphs, lists, tables, code with Copy, quotes and links to pages of
// the app. A picture or a chart is a note that says to open it on the PC. It draws only what `richparse` allows: no
// HTML, no script, nothing from an address on a network. What the agent wrote is never translated; the words of the
// app around it are.

type Open = ((address: string) => void) | undefined;

/** What a reply is drawn already doing: a table opened, a chart as its table, a link held to read its address. */
export interface ReplyView {
  expandTables?: boolean | undefined;
  chartAsTable?: boolean | undefined;
  hover?: string | undefined;
}

interface Draw {
  onOpen: Open;
  ink: string;
  view: ReplyView;
}

const textOf = (ink: string, size: number = scale.md): TextStyle => ({ color: ink, fontSize: size, lineHeight: Math.round(size * lineHeight.normal) });

/** The spans of one text. A press opens a link; a long press shows where it goes, below the text. */
function Words({ spans, draw, style, header = false }: { spans: readonly Span[]; draw: Draw; style?: TextStyle | undefined; header?: boolean | undefined }) {
  const colors = useColors();
  const named = draw.view.hover;
  const [held, setHeld] = useState<string | null>(() => (spans.some((span) => span.kind === "link" && span.address === named) ? (named ?? null) : null));
  return (
    <View style={{ flexShrink: 1, gap: space[1], minWidth: 0 }}>
      <NativeText translate="no" selectable accessibilityRole={header ? "header" : undefined} style={{ ...textOf(draw.ink), ...style }}>
        {spans.map((span, at) => {
          switch (span.kind) {
            case "link":
              return (
                <NativeText
                  key={at}
                  accessibilityRole="link"
                  accessibilityHint={span.address}
                  onPress={openInApp(span.address, draw.onOpen)}
                  onLongPress={() => setHeld(held === span.address ? null : span.address)}
                  style={{ color: colors.text.link, textDecorationLine: "underline" }}
                >
                  {span.text}
                </NativeText>
              );
            case "code":
              return (
                <NativeText key={at} style={{ backgroundColor: colors.bg.raised, fontFamily: MONO, fontSize: scale.sm }}>
                  {span.text}
                </NativeText>
              );
            case "strong":
              return (
                <NativeText key={at} style={{ fontWeight: weights.bold }}>
                  {span.text}
                </NativeText>
              );
            case "text":
              return span.text;
          }
        })}
      </NativeText>
      {held === null ? null : (
        <NativeText translate="no" numberOfLines={2} style={{ color: colors.text.muted, fontFamily: MONO, fontSize: scale.xs }}>
          {held}
        </NativeText>
      )}
    </View>
  );
}

const SHOWN_LINKS = 4;

/** "Open: rev_demo - carry_demo": the links of a group in one line; past four the rest wait behind "+3 more". */
function LinkRow({ label, links, draw }: { label: string; links: readonly { text: string; address: string }[]; draw: Draw }) {
  const colors = useColors();
  const [all, setAll] = useState(false);
  const shown = all ? links.slice(0, 200) : links.slice(0, SHOWN_LINKS);
  return (
    <View style={{ alignItems: "center", columnGap: space[4], flexDirection: "row", flexWrap: "wrap" }}>
      <NativeText translate="no" style={{ color: colors.text.muted, fontSize: scale.md }}>{`${label}:`}</NativeText>
      {shown.map((link, at) => (
        <Words key={at} spans={[{ kind: "link", ...link }]} draw={draw} style={{ paddingVertical: space[2] }} />
      ))}
      {links.length > SHOWN_LINKS ? <Button variant="link" size="sm" label={all ? "Show fewer" : `+${links.length - SHOWN_LINKS} more`} onPress={() => setAll(!all)} /> : null}
    </View>
  );
}

const CODE_LINES = 200;
const CODE_CHARS = 10_000;

/** Code with its language and Copy, which copies all of it; a very long one is drawn in steps. */
function Code({ text, lang, ink }: { text: string; lang: string | undefined; ink: string }) {
  const colors = useColors();
  const [steps, setSteps] = useState(1);
  const shown = useMemo(() => text.slice(0, CODE_CHARS * steps).split("\n", CODE_LINES * steps).join("\n"), [text, steps]);
  return (
    <View style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, minWidth: 0 }}>
      <View style={{ alignItems: "center", borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexDirection: "row", justifyContent: "space-between", paddingLeft: space[4] }}>
        <NativeText translate="no" style={{ color: colors.text.muted, fontFamily: MONO, fontSize: scale.xs }}>
          {lang ?? "text"}
        </NativeText>
        <CopyButton text={text} label="Copy code" />
      </View>
      <ScrollView horizontal nestedScrollEnabled accessibilityLabel={lang ? `Code, ${lang}` : "Code"} contentContainerStyle={{ padding: space[4] }}>
        <NativeText translate="no" selectable style={{ color: ink, fontFamily: MONO, fontSize: scale.sm }}>
          {shown}
        </NativeText>
      </ScrollView>
      {shown.length < text.length ? (
        <View style={{ paddingHorizontal: space[4] }}>
          <Button variant="link" size="sm" label="Show more" context="of the code" onPress={() => setSteps(steps + 1)} />
        </View>
      ) : null}
    </View>
  );
}

const HEADING = { 1: scale.xl, 2: scale.lg, 3: scale.md } as const;

function BlockView({ block, draw }: { block: Block; draw: Draw }) {
  const colors = useColors();
  switch (block.kind) {
    case "p":
      return <Words spans={block.spans} draw={draw} />;
    case "heading":
      return (
        <Words
          header
          spans={block.spans}
          draw={draw}
          style={{ ...textOf(block.level === 3 ? colors.text.muted : draw.ink, HEADING[block.level]), fontWeight: weights.bold, marginTop: space[1] }}
        />
      );
    case "quote":
      return (
        <Quote>
          <Words spans={block.spans} draw={{ ...draw, ink: colors.text.muted }} />
        </Quote>
      );
    case "ul":
    case "ol":
      return (
        <View accessibilityRole="list" style={{ gap: space[1] }}>
          {block.items.map((item, at) => (
            <View key={at} style={{ flexDirection: "row", gap: space[2] }}>
              <NativeText style={{ ...textOf(draw.ink), minWidth: 18, ...TABULAR }}>{block.kind === "ol" ? `${block.start + at}.` : "•"}</NativeText>
              <Words spans={item} draw={draw} />
            </View>
          ))}
        </View>
      );
    case "table":
      return (
        <MarkdownTable
          head={block.head}
          rows={block.rows}
          numeric={block.numeric}
          expanded={draw.view.expandTables}
          cell={(spans) => <Words spans={spans} draw={draw} style={{ fontSize: scale.sm, lineHeight: Math.round(scale.sm * lineHeight.normal), ...TABULAR }} />}
        />
      );
    case "code":
      return <Code text={block.text} lang={block.lang} ink={draw.ink} />;
    case "image":
      return <Figure alt={block.alt} caption={block.caption} />;
    case "chart":
      return <ChartBlock chart={block.chart} asTable={draw.view.chartAsTable} />;
    case "links":
      return <LinkRow label={block.label} links={block.links} draw={draw} />;
  }
}

/** About how much of a long answer is drawn at once: 300 short lines, or 60 KB of text. */
const STEP = 300;

export interface MarkdownReplyProps {
  text: string;
  /** Go to a page of the app that a link names. */
  onOpen?: Open;
  /** Greyed: the part of a reply that was written before it stopped. */
  muted?: boolean | undefined;
  view?: ReplyView | undefined;
}

const PLAIN: ReplyView = {};

/** A long chat draws many replies while one is written: one whose text did not change is not drawn again. */
export const MarkdownReply = memo(function MarkdownReply({ text, onOpen, muted = false, view = PLAIN }: MarkdownReplyProps) {
  const colors = useColors();
  const [steps, setSteps] = useState(1);
  const { blocks, more } = useMemo(() => firstBlocks(text, STEP * steps), [text, steps]);
  const draw: Draw = { onOpen, ink: muted ? colors.text.muted : colors.text.default, view };
  return (
    <View style={{ gap: space[2], minWidth: 0 }}>
      {blocks.map((block, at) => (
        <BlockView key={at} block={block} draw={draw} />
      ))}
      {more ? <Button variant="link" label="Show more" context="of the reply" onPress={() => setSteps(steps + 1)} /> : null}
    </View>
  );
});

import { ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { parseReply, type Block, type Span } from "./richparse";
import { MONO, TABULAR, size as scale, useColors, weight as weights } from "./theme";

/** A press of a link goes through the app's router: what the press does, or nothing where there is no router. */
export function openInApp(address: string, onOpen: ((address: string) => void) | undefined): (() => void) | undefined {
  return onOpen ? () => onOpen(address) : undefined;
}

function Spans({ spans, onOpen }: { spans: Span[]; onOpen: ((address: string) => void) | undefined }) {
  const colors = useColors();
  return (
    <>
      {spans.map((span, at) => {
        switch (span.kind) {
          case "link":
            return (
              <NativeText
                key={at}
                accessibilityRole="link"
                accessibilityHint={span.address}
                onPress={openInApp(span.address, onOpen)}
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
            return <NativeText key={at}>{span.text}</NativeText>;
        }
      })}
    </>
  );
}

function BlockView({ block, onOpen, ink }: { block: Block; onOpen: ((address: string) => void) | undefined; ink: string }) {
  const colors = useColors();
  const text = { color: ink, fontSize: scale.md, lineHeight: Math.round(scale.md * 1.45) } as const;
  switch (block.kind) {
    case "p":
      return (
        <NativeText style={text}>
          <Spans spans={block.spans} onOpen={onOpen} />
        </NativeText>
      );
    case "ul":
    case "ol":
      return (
        <View accessibilityRole="list" style={{ gap: space[1] }}>
          {block.items.map((item, at) => (
            <View key={at} style={{ flexDirection: "row", gap: space[2] }}>
              <NativeText style={{ ...text, minWidth: 18, ...TABULAR }}>{block.kind === "ol" ? `${block.start + at}.` : "•"}</NativeText>
              <NativeText style={{ ...text, flex: 1 }}>
                <Spans spans={item} onOpen={onOpen} />
              </NativeText>
            </View>
          ))}
        </View>
      );
    case "table":
      return (
        <ScrollView horizontal accessibilityLabel={`Table: ${block.head.join(", ")}`} style={{ borderColor: colors.border.default, borderWidth: borderWidth.thin }}>
          <View>
            <View style={{ backgroundColor: colors.bg.raised, flexDirection: "row" }}>
              {block.head.map((cell, column) => (
                <View key={column} style={{ alignItems: block.numeric[column] ? "flex-end" : "flex-start", minHeight: target.row, justifyContent: "center", paddingHorizontal: space[2], width: 110 }}>
                  <NativeText style={{ ...text, fontWeight: weights.bold }}>{cell}</NativeText>
                </View>
              ))}
            </View>
            {block.rows.map((row, at) => (
              <View key={at} style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row" }}>
                {row.map((cell, column) => (
                  <View key={column} style={{ alignItems: block.numeric[column] ? "flex-end" : "flex-start", minHeight: target.row, justifyContent: "center", paddingHorizontal: space[2], width: 110 }}>
                    <NativeText style={{ ...text, ...(block.numeric[column] ? TABULAR : {}) }}>
                      <Spans spans={cell} onOpen={onOpen} />
                    </NativeText>
                  </View>
                ))}
              </View>
            ))}
          </View>
        </ScrollView>
      );
    case "code":
      return (
        <ScrollView horizontal accessibilityLabel="Code" style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin }} contentContainerStyle={{ padding: space[3] }}>
          <NativeText style={{ color: ink, fontFamily: MONO, fontSize: scale.sm }}>{block.text}</NativeText>
        </ScrollView>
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
  const colors = useColors();
  const ink = muted ? colors.text.muted : colors.text.default;
  return (
    <View translate="no" style={{ gap: space[2], minWidth: 0 }}>
      {parseReply(text).map((block, at) => (
        <BlockView key={at} block={block} onOpen={onOpen} ink={ink} />
      ))}
    </View>
  );
}

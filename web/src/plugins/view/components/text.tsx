import { Heading, Icon, Notice, Stack } from "../../../design/primitives";
import { ViewBadge, ViewText } from "../parts/viewtext";
import type { Registry } from "../registry";
import { pick, TEXT_TONE, TONE_ICON } from "../tones";

// Text, Heading, Badge and Alert: words, as text nodes. Nothing here reads a string as markup, an address or a style, and nothing turns
// one into a link.

const ALERT_TONE = { info: "info", warn: "warning", error: "danger", success: "success" } as const;
const LEVEL = { 1: 1, 2: 2, 3: 3 } as const;
const text = (value: unknown): string => (typeof value === "string" ? value : "");

export const TEXT_RENDERERS: Pick<Registry, "Text" | "Heading" | "Badge" | "Alert"> = {
  Text: (node) => {
    const { tone, size, weight, mono } = node.props;
    const shown = pick(TEXT_TONE, tone, "default");
    const body = (
      <ViewText tone={shown} size={size === "sm" ? "sm" : undefined} weight={weight === "bold" ? "bold" : undefined} mono={mono === true}>
        {text(node.props.text)}
      </ViewText>
    );
    return tone === "up" || tone === "down" ? (
      <Stack direction="row" gap={1} align="center">
        <Icon name={tone === "up" ? "arrowUp" : "arrowDown"} size={14} />
        {body}
      </Stack>
    ) : (
      body
    );
  },
  // The page's own title is the plugin tab's h1, so a plugin's level 1 is an h2, and levels 2 and 3 are h3 in two sizes.
  Heading: (node) => {
    const level = pick(LEVEL, node.props.level, 2);
    return (
      <Heading level={level === 1 ? 2 : 3} size={level === 1 ? "xl" : level === 2 ? "lg" : "md"}>
        {text(node.props.text)}
      </Heading>
    );
  },
  Badge: (node) => <ViewBadge label={text(node.props.text)} tone={pick(TEXT_TONE, node.props.tone, "default")} icon={pick(TONE_ICON, node.props.tone, "circle")} />,
  Alert: (node) => {
    const tone = pick(ALERT_TONE, node.props.tone, "info");
    const title = node.props.title;
    return typeof title === "string" ? (
      <Notice tone={tone} title={title}>
        {text(node.props.text)}
      </Notice>
    ) : (
      <Notice tone={tone} title={text(node.props.text)} />
    );
  },
};

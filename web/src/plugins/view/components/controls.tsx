import { Button, Select, Stack, Switch } from "../../../design/primitives";
import { useT } from "../i18n";
import { ControlStatus } from "../parts/viewparts";
import type { Registry, RenderCtx } from "../registry";
import { pick } from "../tones";

// Button, Select and Toggle: the three controls. A control is controlled: it shows the `value` of the last tree. A press is sent as
// `view.event {key, value}` and the control shows a pending state until the plugin sends the next tree; after 3 s it says "No answer"
// and offers Retry, which sends the same event again. The key is the plugin's: it is never drawn, never an id, and never an address.

const BUTTON_VARIANT = { default: "secondary", accent: "primary", danger: "danger" } as const;
const text = (value: unknown): string => (typeof value === "string" ? value : "");

/** What follows a control after a press: nothing, a spinner and Sending, or No answer and Retry. */
function Status({ keyOf, ctx, label, retry }: { keyOf: string; ctx: RenderCtx; label: string; retry: () => void }) {
  if (ctx.noAnswer?.has(keyOf)) {
    return <ControlStatus state="noanswer" onRetry={retry} context={label} />;
  }
  return ctx.pending.has(keyOf) ? <ControlStatus state="pending" context={label} /> : null;
}

export const CONTROL_RENDERERS: Pick<Registry, "Button" | "Select" | "Toggle"> = {
  Button: (node, ctx, path) => {
    const key = node.key ?? path;
    const { disabled, busy } = node.props;
    const press = () => ctx.send({ key, value: true });
    return (
      <Stack direction="row" gap={2} align="center" wrap>
        <Button
          label={text(node.props.label)}
          variant={pick(BUTTON_VARIANT, node.props.tone, "secondary")}
          disabled={disabled === true}
          busy={busy === true || ctx.pending.has(key)}
          onPress={press}
        />
        <Status keyOf={key} ctx={ctx} label={text(node.props.label)} retry={press} />
      </Stack>
    );
  },
  Select: (node, ctx, path) => <ViewSelect node={node} ctx={ctx} path={path} />,
  Toggle: (node, ctx, path) => {
    const key = node.key ?? path;
    const value = node.props.value === true;
    const change = (next: boolean) => ctx.send({ key, value: next });
    return (
      <Stack gap={1}>
        <Switch label={text(node.props.label)} checked={value} disabled={node.props.disabled === true} onChange={change} />
        <Status keyOf={key} ctx={ctx} label={text(node.props.label)} retry={() => change(!value)} />
      </Stack>
    );
  },
};

function ViewSelect({ node, ctx, path }: { node: Parameters<Registry["Select"]>[0]; ctx: RenderCtx; path: string }) {
  const t = useT();
  const key = node.key ?? path;
  const options = (Array.isArray(node.props.options) ? node.props.options : []).map((option) => ({ value: text(option.value), label: text(option.label) }));
  const value = text(node.props.value);
  const empty = options.length === 0;
  return (
    <Stack gap={1}>
      <Select
        label={text(node.props.label)}
        value={value}
        options={options}
        disabled={node.props.disabled === true || empty}
        placeholder={empty ? t("No options") : undefined}
        onChange={(next) => ctx.send({ key, value: next })}
        fit
      />
      <Status keyOf={key} ctx={ctx} label={text(node.props.label)} retry={() => ctx.send({ key, value })} />
    </Stack>
  );
}

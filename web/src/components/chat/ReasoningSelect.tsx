import { useQuery } from "@tanstack/react-query";
import { chatReasoning } from "../../api/chat";
import { Select, type Option } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";

/** The reasoning level pick of a chat: "" is the harness's own level, which sends nothing. */
export const NO_REASONING = "";

/** The model as `chat reasoning --model` takes it: "default" leaves the choice to the harness. */
const modelOf = (model: string): string => (model === "default" ? "" : model);

/** The reasoning dropdown of Chat and the Bot Dock, next to the harness and model one. Its levels are the ones
 * `chat reasoning` lists for the harness and model that would answer; a harness with no levels shows nothing. */
export function ReasoningSelect(props: {
  harness: string;
  model: string;
  /** The level picked, or NO_REASONING. */
  value: string;
  onChange: (level: string) => void;
  disabled?: boolean | undefined;
}) {
  const { t } = useI18n();
  const { harness, model, value } = props;
  const levels = useQuery({
    queryKey: ["chat-reasoning", harness, modelOf(model)],
    queryFn: () => chatReasoning(harness, modelOf(model) || undefined),
    enabled: harness !== "",
    staleTime: 60_000,
  });
  const items = levels.data?.items ?? [];
  if (items.length === 0) {
    return null;
  }
  const label = t("chat.reasoning");
  // The control shows the label of the option picked, so it is short: "Reasoning" until a level is picked, then "Reasoning high".
  const options: Option[] = [
    { value: NO_REASONING, label, hint: t("chat.reasoningDefault") },
    ...items.map((level) => ({ value: level, label: `${label} ${level}` })),
  ];
  return <Select bare look="ghost" label={label} value={value} options={options} onChange={props.onChange} disabled={props.disabled} />;
}

import { Text } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";

/** The line under the harness picker (and its footnote) of a chat that has messages, once the harness picked is not the one of its last
 * turn (`harnessSwitched`): the new harness starts a conversation of its own and does not see them (Spec 26 section
 * 9.2.2). It goes away with the next turn, whose message names the new harness. */
export function HarnessNotice({ harness }: { harness: string }) {
  const { t } = useI18n();
  return (
    <div className="px-2">
      <Text size="sm" tone="muted" announce>
        {t("chat.harnessSwitched", { harness })}
      </Text>
    </div>
  );
}

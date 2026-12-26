import type { ChatEntry } from "../../design/contract/chatList";
import { Notice, Spinner, Stack, Text } from "../../design/primitives";
import { WORK_WORD, lineOf } from "../chats/chats";

/** What the chat does on its computer when this device did not ask: the row of the list says the same. Null where there is
 * nothing to say. */
export function WorkLine({ entry }: { entry: ChatEntry }) {
  if (entry.state === "waiting") {
    return (
      <Notice tone="warning" title={lineOf(entry) ?? WORK_WORD.waiting}>
        A yes in this chat does not approve it. Do it yourself on the computer, or write below how to go on.
      </Notice>
    );
  }
  if (entry.state === "working") {
    return (
      <Stack direction="row" gap={3} align="center">
        <Spinner label={WORK_WORD.working} />
        <Text size="sm" tone="muted" announce>
          {lineOf(entry) ?? WORK_WORD.working}
        </Text>
      </Stack>
    );
  }
  return null;
}

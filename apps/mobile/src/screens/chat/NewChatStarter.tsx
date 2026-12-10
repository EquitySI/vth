import { useReducer } from "react";
import type { ChatApi, ChatBotChoice } from "../../design/contract/chat";
import { toErrorView } from "../shared/resource";
import { chatReducer, initialChatUi, refusalText } from "./chat";
import { chatAddress } from "./context";
import { NewChatSheet } from "./NewChatSheet";

// The New chat sheet for a screen that is not Chat (the Bots list's add button): it asks for the harnesses, starts
// the chat and opens it.

export function useNewChat(api: ChatApi, navigate: (address: string) => void, bots: readonly ChatBotChoice[], engines?: Readonly<Record<string, string>>) {
  const [ui, dispatch] = useReducer(chatReducer, initialChatUi);
  const form = ui.dialog?.kind === "new" ? ui.dialog : null;
  const refused = (error: unknown) => dispatch({ type: "dialogRefused", message: refusalText(toErrorView(error)) });
  const open = () => {
    dispatch({ type: "openNew", bot: "" });
    api.harnesses().then((harnesses) => dispatch({ type: "harnesses", harnesses }), refused);
  };
  const sheet = form ? (
    <NewChatSheet
      form={form}
      bots={bots}
      engines={engines}
      handlers={{
        onClose: () => dispatch({ type: "closeDialog" }),
        onStart: (bot) => {
          dispatch({ type: "newBot", bot });
          dispatch({ type: "dialogSending" });
          api.newSession({ bot_id: bot === "" ? null : bot, harness: bot === "" ? form.harness : null }).then((session) => {
            dispatch({ type: "closeDialog" });
            navigate(chatAddress(session.id, null));
          }, refused);
        },
      }}
    />
  ) : null;
  return { open, sheet };
}

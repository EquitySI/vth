import type { ReactElement } from "react";
import { act, screen } from "@testing-library/react-native";
import type { AgentRow } from "../../../design/contract/agents";
import type { Computer } from "../../../design/contract/computers";
import { vi } from "../../../design/i18n/vi";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { SCOUT, PAGE, HARNESSES, full, listPicture, pagePicture } from "../../agents/__tests__/pictures";
import { SKILLS, TEMPLATES } from "../../agents/__tests__/world";
import { initialAgentUi, type AgentUi } from "../../agents/AgentPageView";
import { NewAgentSheet } from "../../agents/NewAgentSheet";
import { blankAgent, initialNewAgent, type NewAgentUi } from "../../agents/newAgent";
import type { AgentPageData, AgentPlace } from "../../agents/page";
import { rolesOf } from "../../agents/team";
import { TeamView, type TeamUi } from "../../agents/TeamView";
import { ConnectionNotice } from "../../app-shell/ConnectionNotice";
import { ChatDialogs } from "../../chat/ChatDialogs";
import type { ChatDialog } from "../../chat/chat";
import { ChatsView } from "../../chats/ChatsView";
import { chatsReducer, initialChatsUi } from "../../chats/chats";
import { chat, listOf as chatsOf } from "../../chats/__tests__/entries";
import { ComputerPage, type ComputerAsk } from "../../computers/ComputerPage";
import { ComputersList } from "../../computers/ComputersList";
import { FeedPicture, readyFeed } from "../../feed/__tests__/feedParts";
import { BRIEF, Detail, READY, listOf as schedulesOf, page as scheduleOf, schedulesPicture } from "../../schedules/__tests__/pictures";
import type { ScheduleRow } from "../../schedules/client";
import { Frame, WORKSTATION, wordsShown } from "./states";

// A name or a text that the computer sent is nobody's to translate. Here each of them is also a text the catalog has: a name that
// is one of its words, and a sentence that one of its patterns would take ("Runs {}").

const NAME = "Members";
const SAYS = "Runs backtests for the team.";
const NAME_VI = vi[NAME]!;

const agent: AgentRow = { ...SCOUT, name: NAME, description: SAYS };
const computer: Computer = { ...WORKSTATION, name: NAME };
const roles = [{ ...TEMPLATES[0]!, name: NAME, description: SAYS, department: NAME }];
const item: ScheduleRow = { ...BRIEF, name: NAME, bot_name: NAME, prompt: SAYS };
const talk = chat("s_1", NAME, 5, { agent: { id: "scout", name: NAME, avatar: null }, computer });
const page: AgentPageData = { ...PAGE, agent, department: NAME, lead: NAME, chats: [{ ...PAGE.chats[0]!, title: NAME }], schedules: [{ ...PAGE.schedules[0]!, name: NAME }] };

const agentAt = (place: AgentPlace, ui: Partial<AgentUi> = {}, over: Partial<Parameters<typeof pagePicture>[0]> = {}) =>
  pagePicture({ state: full(page), place, computer: "workstation", ui: { ...initialAgentUi, ...ui }, ...over });
const skills = { state: full([{ ...SKILLS[0]!, name: NAME, description: SAYS }]) };
const newAgent = (ui: NewAgentUi) =>
  listPicture({
    team: <NewAgentSheet ui={ui} roles={full(roles)} engines={{ harnesses: HARNESSES, loading: false }} taken={[]} onUi={noop} onRole={noop} onCreate={noop} onRetryRoles={noop} onClose={noop} />,
  });
const team = (ui: TeamUi) =>
  listPicture({ team: <TeamView state={full(rolesOf(roles, []))} asked={rolesOf(roles, []).open} ui={ui} handlers={{ onRetry: noop, onPicking: noop, onPick: noop, onAsk: noop, onHire: noop, onClose: noop, onBlank: noop }} /> });
const dialog = (what: ChatDialog) => (
  <Frame address="/chat">
    <ChatDialogs dialog={what} handlers={{ onTitle: noop, onConfirm: noop, onClose: noop }} />
  </Frame>
);
const computerPage = (ask: ComputerAsk) => (
  <Frame address="/computers">
    <ComputerPage computer={computer} current={false} trying={false} last={false} ask={ask} onUse={noop} onPair={noop} onRename={noop} onName={noop} onSave={noop} onForget={noop} onForgetYes={noop} onClose={noop} onBack={noop} />
  </Frame>
);
const chats = (sheet: boolean) => (
  <Frame address="/chat">
    <ChatsView state={full(chatsOf([talk], { silent: [{ id: "c_2", name: NAME }] }))} ui={sheet ? chatsReducer(initialChatsUi, { type: "sheet", open: true }) : initialChatsUi} computers={[computer, { ...computer, id: "c_2" }]} current={undefined} news={undefined} onUi={noop} onRetry={noop} onOpen={noop} onNew={noop} />
  </Frame>
);
const link = { connection: "unreachable", onRetry: noop } as const;

/** What is drawn, and the texts of it that hold the name or the sentence as they came. */
const PLACES: [string, () => ReactElement, string[]][] = [
  ["the Feed", () => <FeedPicture data={readyFeed({ chats: full(chatsOf([talk])), agents: full({ items: [agent] }), computers: full([computer, { ...computer, id: "c_2" }]) })} />, [NAME]],
  ["Chats", () => chats(false), [NAME, `${NAME} không trả lời. Chat của máy này không có trong danh sách.`]],
  ["the filter of Chats", () => chats(true), [NAME]],
  ["the Agents list", () => listPicture({ state: full({ items: [agent] }), chats: [talk] }), [NAME]],
  ["an agent", () => agentAt("chats"), [NAME, SAYS]],
  ["an agent that is off", () => agentAt("chats", {}, { active: false }), [`${NAME} đang tắt`]],
  ["the skills of an agent", () => agentAt("skills", {}, { skills }), [NAME, SAYS]],
  ["the schedules of an agent", () => agentAt("schedules"), [NAME, `Chạy ngay ${NAME}`]],
  ["the question before Delete", () => agentAt("settings", { remove: { sending: false, failure: null } }), [`Xóa ${NAME}?`]],
  ["the roles of New agent", () => newAgent(initialNewAgent), [NAME, SAYS]],
  ["the form of New agent", () => newAgent({ ...blankAgent, role: roles[0]! }), [`Từ vai ${NAME}`]],
  ["the cards of the roles", () => team({ picked: null, hire: null }), [NAME, SAYS]],
  ["the cards while roles are picked", () => team({ picked: [], hire: null }), [NAME, SAYS, `${NAME}, ${NAME}, ${SAYS}`]],
  ["the question before Hire", () => team({ picked: null, hire: { plan: [{ template: roles[0]!.id, name: NAME, state: "waiting", text: null, tap: null, before: [], agent: null }], phase: "ask" } }), [NAME, SAYS]],
  ["Schedules", () => schedulesPicture({ state: full(schedulesOf([item])) }), [NAME, `Lịch chạy của ${NAME}`]],
  ["a run that started", () => schedulesPicture({ state: full(READY), change: { name: NAME, status: "running" } as never }), []],
  ["a schedule", () => schedulesPicture({ state: full(schedulesOf([item])), detail: <Detail state={full(scheduleOf(item))} /> }), [NAME, SAYS]],
  ["the question before Run now", () => schedulesPicture({ detail: <Detail state={full(scheduleOf(item))} ui={{ asking: true }} /> }), [`Chạy ${NAME} ngay?`]],
  ["Renew of Home", () => dialog({ kind: "renew", home: "s_home", agent: { id: "scout", name: NAME }, unconfirmed: false, sending: false, refusal: null }), []],
  ["Delete of a chat", () => dialog({ kind: "delete", title: NAME, messages: 2, unconfirmed: false, sending: false, refusal: null }), [NAME]],
  ["the paired computers", () => <Frame address="/computers"><ComputersList state={full([computer])} current={computer.id} opening={null} open={null} onOpen={noop} onPair={noop} onRetry={noop} onBack={noop} /></Frame>, [NAME]],
  ["the question before Forget", () => computerPage({ what: "forget", busy: false, problem: null }), [NAME, `Quên ${NAME}?`]],
  ["a computer that cannot be reached", () => <ConnectionNotice link={link as never} computer={computer} />, []],
];

describe("a text that the computer sent", () => {
  it.each(PLACES)("stays as it came in Vietnamese: %s", async (_, draw, texts) => {
    await renderIn(draw(), "light", "vi");
    await act(async () => undefined);
    const said = wordsShown();
    expect(said.filter((text) => text.includes(NAME_VI) || text.includes("Chạy backtests"))).toEqual([]);
    expect(said.some((text) => text.includes(NAME))).toBe(true);
    expect(texts.filter((text) => !said.includes(text))).toEqual([]);
  });

  it.each(PLACES)("shows no mark of the app around it, in both languages: %s", async (_, draw) => {
    for (const locale of ["en", "vi"] as const) {
      await renderIn(draw(), "light", locale);
      expect(JSON.stringify(screen.toJSON(), (key, value: unknown) => (key.startsWith("on") ? undefined : value))).not.toMatch(/[\u2068\u2069]/);
      await screen.unmount();
    }
  });
});

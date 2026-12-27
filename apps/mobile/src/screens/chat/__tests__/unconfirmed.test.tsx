import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure } from "../../shared/__tests__/pc";
import { NOW, button, computer, openPlace, settle, wait, type Computer } from "./place";

// Rename and Delete of a chat whose answer never came: the computer may have done it, so neither says that it did not, and
// nothing is sent again until the person does.

let on: Computer;

beforeEach(() => {
  jest.useFakeTimers({ now: NOW });
  on = computer();
  setWidth(390);
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

const breaks = (verb: string, kind: ConstructorParameters<typeof RemoteError>[0]) => {
  const answer = on.pc.run.getMockImplementation();
  on.pc.run.mockImplementation(async (argv: string[]) => {
    if (argv[1] === "sessions" && argv[2] === verb) {
      throw new RemoteError(kind, "The PC did not answer in time.", kind === "SERVER" ? 502 : 0);
    }
    return answer?.(argv);
  });
};

type Locale = "en" | "vi";
const menu = async (locale: Locale, name: string) => {
  await openPlace(on, { session: "s_1" }, locale);
  await fireEvent.press(button(locale === "vi" ? "Thao tác với chat" : "Chat actions"));
  await fireEvent.press(screen.getByRole("menuitem", { name }));
};
const rename = async (locale: Locale) => {
  await menu(locale, locale === "vi" ? "Đổi tên chat" : "Rename chat");
  await fireEvent.changeText(screen.getByDisplayValue("Paper overnight"), "Fees");
  await fireEvent.press(button(locale === "vi" ? "Lưu" : "Save"));
  await settle();
};
const remove = async (locale: Locale) => {
  await menu(locale, locale === "vi" ? "Xóa chat" : "Delete chat");
  await fireEvent.press(button(locale === "vi" ? "Xóa chat" : "Delete chat"));
  await settle();
};

const KINDS = ["NETWORK", "TIMEOUT", "SERVER", "BAD_RESPONSE"] as const;

it.each(KINDS)("PHA-R1 a rename after %s is called not confirmed, and is sent once", async (kind) => {
  breaks("rename", kind);
  await rename("en");
  expect(screen.getByText("The new title is not confirmed")).toBeTruthy();
  expect(screen.getByText("The computer may have it. Look in Chats before you try again.")).toBeTruthy();
  expect(screen.queryByText("The chat was not renamed")).toBeNull();
  await wait(10 * 60_000);
  expect(on.changes()).toHaveLength(1);
});

it.each(KINDS)("PHA-R1 a delete after %s is called not confirmed, and is sent once", async (kind) => {
  breaks("delete", kind);
  await remove("en");
  expect(screen.getByText("The delete is not confirmed")).toBeTruthy();
  expect(screen.getByText("The chat may be gone. Look in Chats before you try again.")).toBeTruthy();
  expect(screen.queryByText("The chat was not deleted")).toBeNull();
  expect(on.gone).toEqual([]);
  await wait(10 * 60_000);
  expect(on.changes()).toHaveLength(1);
});

it("says both in Vietnamese", async () => {
  breaks("rename", "TIMEOUT");
  await rename("vi");
  expect(screen.getByText("Chưa xác nhận được tên mới")).toBeTruthy();
  expect(screen.getByText("Máy tính có thể đã đổi. Hãy xem trong Chat trước khi thử lại.")).toBeTruthy();
  await cleanup();
  on = computer();
  breaks("delete", "TIMEOUT");
  await remove("vi");
  expect(screen.getByText("Chưa xác nhận được việc xóa")).toBeTruthy();
  expect(screen.getByText("Chat có thể đã bị xóa. Hãy xem trong Chat trước khi thử lại.")).toBeTruthy();
});

it("a refusal still says that nothing was done", async () => {
  on.pc.answers["chat sessions rename"] = failure("BOT_CONFLICT", "The chat is used by a schedule.");
  await rename("en");
  expect(screen.getByText("The chat was not renamed")).toBeTruthy();
  expect(screen.getByText("The chat is used by a schedule.")).toBeTruthy();
  expect(screen.queryByText("The new title is not confirmed")).toBeNull();
});

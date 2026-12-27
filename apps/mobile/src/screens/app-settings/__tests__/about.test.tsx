import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import type { ThisDevice } from "../../../design/contract/devices";
import type { InstallMode, InstallResult, UpdateFlow, UpdateInfo, VersionInfo } from "../../../design/contract/settings";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import { errorState, loadingState } from "../../shared/state";
import { inEveryWay } from "../../shared/__tests__/states";
import { AboutPage, type AboutPageProps } from "../AboutPage";
import type { ComputerUpdate } from "../useComputerUpdate";
import type { AppUpdate } from "../useAppUpdate";
import { FAILURE, NO_KEY, at, full, words, type Locale } from "./states";

// About in each of its states: this app with its update, and the vth of the computer with its own (Spec 16 section 18.28).

const VERSION: VersionInfo = { version: "0.3.0", engine: "0.3.0", python: "3.12.3" };
const DEVICE: ThisDevice = { id: "d_1", name: "Kim's Pixel", paired_at: "2026-11-22T04:30:00Z" };
const APP: AppUpdate = { busy: null, check: null, outcome: null, onCheck: noop, onInstall: noop, onOta: noop };
const UPDATE: ComputerUpdate = { flow: { step: "idle" }, asking: false, onCheck: noop, onAskInstall: noop, onCloseDialog: noop, onInstall: noop };
const INFO: UpdateInfo = {
  current_version: "0.3.0",
  latest_version: "0.4.0",
  update_available: true,
  install_mode: "pip_wheel",
  published_at: "2026-12-05T08:00:00Z",
  notes: "Faster server\n\nSmaller backups",
};
const DONE: InstallResult = { updated: true, version: "0.4.0", restart_required: true, install_mode: "pip_wheel", message: "Installed 0.4.0." };

const about = (props: Partial<AboutPageProps> = {}, flow?: UpdateFlow, more: Partial<ComputerUpdate> = {}) => (
  <AboutPage state={full(VERSION)} appVersion="0.1.0" device={DEVICE} connected app={APP} update={{ ...UPDATE, ...(flow ? { flow } : {}), ...more }} onRetry={noop} onBack={noop} {...props} />
);
const aboutAt = (...parts: Parameters<typeof about>) => at({ page: "about", detail: about(...parts) });
const data = [DEVICE, INFO];
const shows = (locale: Locale, en: string, vi: string) => expect(screen.getAllByText(words(locale, en, vi)).length).toBeGreaterThan(0);
const button = (locale: Locale, en: string, vi: string) => screen.getByRole("button", { name: words(locale, en, vi) });
const installButton = (locale: Locale) => screen.queryByRole("button", { name: words(locale, "Install 0.4.0", "Cài 0.4.0") });

afterEach(async () => {
  await cleanup();
});

describe("app-about", () => {
  it("app-about ready", async () => {
    const onCheck = jest.fn();
    await inEveryWay(aboutAt({}, undefined, { onCheck }), async ({ locale }) => {
      shows(locale, "Version 0.1.0", "Phiên bản 0.1.0");
      expect(screen.getByText("Kim's Pixel")).toBeTruthy();
      await fireEvent.press(button(locale, "Check for updates", "Kiểm tra cập nhật"));
    }, { data });
    expect(onCheck).toHaveBeenCalledTimes(4);
  });

  it.each([
    ["loading", false],
    ["slow", true],
  ])("app-about %s: the versions of the computer are on their way, this app's is there", async (_name, slow) => {
    await inEveryWay(aboutAt({ state: loadingState(slow) }), ({ locale }) => {
      expect(screen.getByLabelText(words(locale, "Loading the versions", "Đang tải các phiên bản"))).toBeTruthy();
      shows(locale, "Version 0.1.0", "Phiên bản 0.1.0");
      expect(button(locale, "Check for a new app", "Kiểm tra ứng dụng mới")).toBeEnabled();
    }, { data });
  });

  it("app-about error", async () => {
    const onRetry = jest.fn();
    await inEveryWay(aboutAt({ state: errorState(FAILURE), onRetry }), async ({ locale }) => {
      shows(locale, "The versions did not load", "Không tải được các phiên bản");
      shows(locale, "Version 0.1.0", "Phiên bản 0.1.0");
      await fireEvent.press(button(locale, "Try again", "Thử lại"));
    }, { data });
    expect(onRetry).toHaveBeenCalledTimes(4);
  });

  it("app-about error of a computer this device has no key for: this app and its update, and nothing to try again", async () => {
    const onCheck = jest.fn();
    await inEveryWay(aboutAt({ state: errorState(NO_KEY), device: null, connected: false, app: { ...APP, onCheck } }), async ({ locale }) => {
      shows(locale, "Version 0.1.0", "Phiên bản 0.1.0");
      expect(screen.queryByText(words(locale, "The versions did not load", "Không tải được các phiên bản"))).toBeNull();
      expect(screen.queryByRole("button", { name: words(locale, "Try again", "Thử lại") })).toBeNull();
      await fireEvent.press(button(locale, "Check for a new app", "Kiểm tra ứng dụng mới"));
    }, { data });
    expect(onCheck).toHaveBeenCalledTimes(4);
  });

  it("app-about large", async () => {
    const info: UpdateInfo = { ...INFO, notes: Array.from({ length: 40 }, (_, at) => `Change ${at + 1} of a long release`).join("\n") };
    await inEveryWay(at({ page: "about", detail: about({}, { step: "checked", info }), prefs: { textSize: "largest" } }), () => {
      expect(screen.getByText("Change 40 of a long release")).toBeTruthy();
    }, { data: [...data, info.notes.split("\n")] });
  });

  it("app-about realtime", async () => {
    await inEveryWay(aboutAt({}, { step: "installing", info: INFO, progress: { stage: "downloading", percent: 37.4, label: "a.whl" } }), ({ locale }) => {
      shows(locale, "Downloading (37 %)", "Đang tải (37 %)");
      expect(installButton(locale)).toBeNull();
    }, { data });
  });

  it("app-about up-to-date", async () => {
    await inEveryWay(aboutAt({}, { step: "checked", info: { ...INFO, latest_version: "0.3.0", update_available: false } }), ({ locale }) => {
      expect(installButton(locale)).toBeNull();
      expect(button(locale, "Check again", "Kiểm tra lại")).toBeEnabled();
    }, { data });
    await renderIn(about({}, { step: "checked", info: { ...INFO, latest_version: null, update_available: false } }));
    expect(screen.getByText("No release is published yet")).toBeTruthy();
  });

  it("app-about update-available", async () => {
    const onAskInstall = jest.fn();
    await inEveryWay(aboutAt({}, { step: "checked", info: INFO }, { onAskInstall }), async ({ locale }) => {
      expect(screen.getByText("Smaller backups")).toBeTruthy();
      await fireEvent.press(installButton(locale)!);
    }, { data: [...data, INFO.notes.split("\n")] });
    expect(onAskInstall).toHaveBeenCalledTimes(4);
  });

  it("app-about confirm-install", async () => {
    const onInstall = jest.fn();
    const onCloseDialog = jest.fn();
    await inEveryWay(aboutAt({}, { step: "checked", info: INFO }, { asking: true, onInstall, onCloseDialog }), async ({ locale }) => {
      const buttons = screen.getAllByRole("button", { name: words(locale, "Install 0.4.0", "Cài 0.4.0") });
      await fireEvent.press(button(locale, "Cancel", "Hủy"));
      await fireEvent.press(buttons.at(-1)!);
    }, { data: [...data, INFO.notes.split("\n")] });
    expect([onInstall.mock.calls.length, onCloseDialog.mock.calls.length]).toEqual([4, 4]);
  });

  it("app-about installed", async () => {
    await inEveryWay(aboutAt({}, { step: "ended", result: DONE }), ({ locale }) => {
      shows(locale, "Vector Trading 0.4.0 is on the computer. Restart vth to run the new version.", "Vector Trading 0.4.0 đã có trên máy tính. Khởi động lại vth để chạy phiên bản mới.");
    }, { data });
  });

  it("app-about install-failed", async () => {
    await inEveryWay(aboutAt({}, { step: "install-failed", failure: { kind: "connection" } }), ({ locale }) => {
      shows(locale, "The install is not confirmed", "Chưa xác nhận được việc cài đặt");
      expect(button(locale, "Check again", "Kiểm tra lại")).toBeEnabled();
      expect(installButton(locale)).toBeNull();
    }, { data });
    await cleanup();
    await renderIn(about({}, { step: "install-failed", failure: { kind: "command", message: "The checksum does not match." } }));
    expect(screen.getByText("The checksum does not match.")).toBeTruthy();
  });
});

it.each<[InstallMode, string]>([
  ["editable_git", "Updated with git, not from here"],
  ["frozen_sidecar", "The desktop app updates this build"],
])("offers no install of a computer that runs %s", async (install_mode, title) => {
  await renderIn(about({}, { step: "checked", info: { ...INFO, install_mode } }));
  expect(screen.getByText(title)).toBeTruthy();
  expect(installButton("en")).toBeNull();
});

it("asks nothing of a computer that is not connected", async () => {
  await renderIn(about({ connected: false }, { step: "checked", info: INFO }));
  expect(installButton("en")).toBeDisabled();
  expect(screen.getByRole("button", { name: "Check again" })).toBeDisabled();
});

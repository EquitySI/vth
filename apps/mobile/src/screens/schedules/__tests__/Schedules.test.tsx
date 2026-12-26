import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { createBotsApi } from "../../../api/bots";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { botsPc, schedule, withStreams } from "../../shared/__tests__/botsPc";
import { failure } from "../../shared/__tests__/pc";
import { NowProvider } from "../../shared/clock";
import { ScheduleDetail } from "../ScheduleDetail";
import { Schedules } from "../Schedules";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-23 on the phone: one bot's schedules with a switch that pauses and resumes with no question, and one schedule with
// its last runs and a Run now that asks first (Spec 16 section 18.23, Spec 30 section 6.10.9).

let pc: ReturnType<typeof botsPc>;

beforeEach(() => {
  pc = botsPc();
  setWidth(390);
});

afterEach(async () => {
  await cleanup();
});

const list = (navigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Schedules api={createBotsApi(pc.transport)} botId="analyst" navigate={navigate} onBack={jest.fn()} />
    </NowProvider>,
  ).then(() => navigate);

const detail = (transport = pc.transport, navigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <ScheduleDetail api={createBotsApi(transport)} botId="analyst" id="morning" navigate={navigate} onBack={jest.fn()} />
    </NowProvider>,
  ).then(() => navigate);

/** A call that the test answers when it chooses: the switch shows its ring until then. */
function held(key: string, answer: unknown) {
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  pc.answers[key] = () => answer;
  const run = pc.run.getMockImplementation() as (argv: string[]) => Promise<unknown>;
  pc.run.mockImplementation(async (argv: string[]) => {
    if (argv.slice(0, 3).join(" ") === key) {
      await gate;
    }
    return run(argv);
  });
  return release;
}

describe("a bot's schedules", () => {
  it("lists the schedules of the bot with their state, trigger, last and next run", async () => {
    await list();

    expect(await screen.findByRole("button", { name: /Open Schedule morning$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open Evening wrap$/ })).toBeTruthy();
    expect(screen.getByText("Analyst")).toBeTruthy();
    expect(screen.getAllByText(/Every weekday at 08:00 \(UTC\)/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/\(UTC\) \(UTC\)/)).toBeNull();
    expect(screen.getAllByText(/Last: OK/)).toHaveLength(2);
    expect(screen.getByRole("switch", { name: "Schedule morning is on" }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByRole("switch", { name: "Evening wrap is on" }).props.accessibilityState).toMatchObject({ checked: false });
    expect(pc.sent().filter((argv) => argv[1] === "schedules")).toEqual([["bots", "schedules", "list", "--", "analyst"]]);
  });

  it("pauses with one tap, no question, and shows the ring until the PC has answered", async () => {
    const release = held("bots schedules pause", undefined);
    pc.answers["bots schedules pause"] = () => ({ scope: "one", schedule: { ...schedule("morning"), enabled: false, status: "paused", next_run_at: null, next_runs: [] }, scheduler_enabled: true });
    await list();
    const toggle = await screen.findByRole("switch", { name: "Schedule morning is on" });

    await fireEvent.press(toggle);

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(/Pause .*\?/)).toBeNull();
    await waitFor(() => expect(screen.getByRole("switch", { name: "Schedule morning is on" }).props.accessibilityState).toMatchObject({ busy: true, checked: true }));
    expect(pc.sent().filter((argv) => argv[2] === "pause")).toEqual([["bots", "schedules", "pause", "--", "analyst", "morning"]]);

    await act(async () => release());

    await waitFor(() => expect(screen.getByRole("switch", { name: "Schedule morning is on" }).props.accessibilityState).toMatchObject({ busy: false, checked: false }));
  });

  it("resumes a paused schedule with one tap", async () => {
    await list();

    await fireEvent.press(await screen.findByRole("switch", { name: "Evening wrap is on" }));

    await waitFor(() => expect(pc.sent().filter((argv) => argv[2] === "resume")).toEqual([["bots", "schedules", "resume", "--", "analyst", "evening"]]));
    await waitFor(() => expect(screen.getByRole("switch", { name: "Evening wrap is on" }).props.accessibilityState).toMatchObject({ checked: true }));
  });

  it("shows the PC's refusal word for word and leaves the switch as it was", async () => {
    pc.answers["bots schedules pause"] = failure("SCHEDULE_BUSY", "A run is in progress.");
    await list();

    await fireEvent.press(await screen.findByRole("switch", { name: "Schedule morning is on" }));

    expect(await screen.findByText("A run is in progress.")).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Schedule morning is on" }).props.accessibilityState).toMatchObject({ checked: true });
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("A run is in progress.")).toBeNull();
  });

  it("opens a schedule", async () => {
    const navigate = await list();

    await fireEvent.press(await screen.findByRole("button", { name: /Open Schedule morning$/ }));

    expect(navigate).toHaveBeenCalledWith("/bots/analyst/schedule/morning");
  });

  it("says when all schedules are paused or no scheduler runs", async () => {
    pc.answers["bots schedules list"] = { items: [schedule("morning")], total: 1, scheduler: { enabled: false, running: true } };
    await list();

    expect(await screen.findByText("All schedules are paused on the PC.")).toBeTruthy();
  });

  it("says that the bot has no schedule, and that they are added on the PC", async () => {
    pc.answers["bots schedules list"] = { items: [], total: 0, scheduler: { enabled: true, running: true } };
    await list();

    expect(await screen.findByText("No schedule")).toBeTruthy();
    expect(screen.getAllByText(/on the PC/).length).toBeGreaterThan(0);
  });

  it("draws the grouped skeleton while it loads, and says why it failed", async () => {
    (pc.run as jest.Mock).mockImplementationOnce(() => new Promise(() => undefined));
    await list();
    expect(screen.getByLabelText("Loading the schedules")).toBeTruthy();
    await cleanup();

    pc.answers["bots schedules list"] = failure("SERVER", "The scheduler is down.");
    await list();
    expect(await screen.findByText("The scheduler is down.")).toBeTruthy();
  });
});

describe("one schedule", () => {
  it("shows its settings, next runs, task and last runs with the chat each opened", async () => {
    const navigate = await detail();

    expect(await screen.findByText("Next runs")).toBeTruthy();
    expect(screen.getByText("Summarise the open positions.")).toBeTruthy();
    expect(screen.getByText("Every weekday at 08:00 (UTC)")).toBeTruthy();
    expect(screen.getByText("Last runs")).toBeTruthy();
    expect(screen.getByText("The harness did not answer.")).toBeTruthy();
    expect(pc.sent().filter((argv) => argv[1] === "schedules").map((argv) => argv.slice(0, 3).join(" "))).toEqual(expect.arrayContaining(["bots schedules show", "bots schedules runs"]));

    await fireEvent.press(screen.getAllByRole("button", { name: /Open its chat$/ })[0] as never);
    expect(navigate).toHaveBeenCalledWith("/chat?session=s_analyst");
  });

  it("pauses from its switch with no question", async () => {
    await detail();

    await fireEvent.press(await screen.findByRole("switch", { name: "Schedule morning is on" }));

    await waitFor(() => expect(screen.getByRole("switch", { name: "Schedule morning is on" }).props.accessibilityState).toMatchObject({ checked: false }));
    expect(pc.sent().filter((argv) => argv[2] === "pause")).toEqual([["bots", "schedules", "pause", "--", "analyst", "morning"]]);
  });

  it("asks before Run now, and sends nothing when the question is cancelled", async () => {
    const streams = withStreams(pc);
    await detail(streams.transport);

    await fireEvent.press(await screen.findByRole("button", { name: /^Run now/ }));
    expect(await screen.findByText("Run Schedule morning now?")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByText("Run Schedule morning now?")).toBeNull();
    expect(streams.streamed()).toEqual([]);
  });

  it("runs it now once the person said yes, shows Running until the turn ends, then reads again", async () => {
    const streams = withStreams(pc);
    await detail(streams.transport);
    await fireEvent.press(await screen.findByRole("button", { name: /^Run now/ }));

    await fireEvent.press(await screen.findByRole("button", { name: "Run" }));

    expect(streams.streamed()).toEqual([["bots", "schedules", "run", "--ndjson", "--", "analyst", "morning"]]);
    expect(await screen.findByText("Running")).toBeTruthy();
    const reads = pc.run.mock.calls.length;

    await act(async () => streams.finish({ ok: true, schema: "vt.test.v1", data: {} } as never));

    await waitFor(() => expect(screen.queryByText("Running")).toBeNull());
    await waitFor(() => expect(pc.run.mock.calls.length).toBeGreaterThan(reads));
  });

  it("shows the PC's refusal of Run now word for word", async () => {
    const streams = withStreams(pc);
    await detail(streams.transport);
    await fireEvent.press(await screen.findByRole("button", { name: /^Run now/ }));
    await fireEvent.press(await screen.findByRole("button", { name: "Run" }));

    await act(async () => streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "SCHEDULE_BUSY", message: "Already running." } } as never));

    expect(await screen.findByText("Already running.")).toBeTruthy();
  });

  it("cannot be run while its bot is off", async () => {
    pc.answers["bots schedules show"] = () => ({ ...schedule("morning"), status: "bot-disabled", next_runs: [] });
    await detail();

    expect((await screen.findByRole("button", { name: /^Run now/ })).props.accessibilityState).toMatchObject({ disabled: true });
  });

  it("draws the detail skeleton while it loads, and says why it failed", async () => {
    (pc.run as jest.Mock).mockImplementation(() => new Promise(() => undefined));
    await detail();
    expect(screen.getByLabelText("Loading the schedule")).toBeTruthy();
    await cleanup();

    const failing = botsPc({ "bots schedules show": failure("SCHEDULE_NOT_FOUND", "No schedule named morning.") });
    await detail(failing.transport);
    expect(await screen.findByText("No schedule named morning.")).toBeTruthy();
  });
});

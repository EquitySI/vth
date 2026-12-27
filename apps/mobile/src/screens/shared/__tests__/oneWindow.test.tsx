import { act, fireEvent, screen } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { ChoiceSheet } from "../../../design/primitives";
import { openOptions } from "../../../design/primitives/testing";
import { noop, renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { NewAgentSheet } from "../../agents/NewAgentSheet";
import { blankAgent, initialNewAgent, type NewAgentUi } from "../../agents/newAgent";
import { TEMPLATES } from "../../agents/__tests__/world";
import { HARNESSES } from "../../chat/__tests__/newChatParts";
import { AddScheduleSheet } from "../../schedules/AddScheduleSheet";
import { emptyForm, type ScheduleForm } from "../../schedules/addSchedule";
import { fullState } from "../state";
import { NOW_ISO } from "./states";

// On iOS a sheet is a window of its own. One that is taken away while it still slides in stays over the page, unseen, and no tap
// reaches the app any more. So the steps of one task stand in one window, also those that an answer of the computer leads to.
// The pair sheet has the same test beside its own.

type Node = { type: unknown; parent: Node | null };
const title = (name: string) => screen.getByRole("header", { name });
/** The native window that the title stands in. */
const windowOf = (name: string): Node => {
  let at = title(name) as unknown as Node;
  while (String(at.type) !== "Modal") {
    at = at.parent!;
  }
  return at;
};
/** All windows that are open. */
const count = () => (JSON.stringify(screen.toJSON()).match(/"type":"Modal"/g) ?? []).length;
const press = (name: string | RegExp) => fireEvent.press(screen.getByRole("button", { name }));

/** Draws the steps one after the other and holds that the window of the first is still the one. */
async function steps(all: [ReactElement, string][]) {
  const [[first, name], ...rest] = all as [[ReactElement, string], ...[ReactElement, string][]];
  const view = await renderIn(first);
  const window = windowOf(name);
  for (const [element, next] of rest) {
    await view.rerender(wrap(element));
    expect(windowOf(next) === window).toBe(true);
    expect(count()).toBe(1);
  }
}

describe("one window for all steps of a sheet", () => {
  it("New schedule: the form, the question whether it may run often, the wait and a refusal", async () => {
    const form: ScheduleForm = { ...emptyForm("form", "UTC"), agent: "scout", name: "Prices", task: "Check them", kind: "interval" };
    const draw = (part: Partial<ScheduleForm>) => <AddScheduleSheet form={{ ...form, ...part }} agents={[{ id: "scout", name: "Scout" }]} onField={noop} onSave={noop} onClose={noop} />;
    await steps([
      [draw({}), "New schedule"],
      [draw({ asking: true }), "It runs often"],
      [draw({ sending: true }), "New schedule"],
      [draw({ failure: { open: false, text: "No." } }), "New schedule"],
    ]);
  });

  it("New schedule: the back button closes the form, leaves the question, and does nothing while the request goes", async () => {
    const [onField, onClose] = [jest.fn(), jest.fn()];
    const form: ScheduleForm = { ...emptyForm("scout", "UTC"), name: "Prices", task: "Check them" };
    const draw = (part: Partial<ScheduleForm>) => <AddScheduleSheet form={{ ...form, ...part }} agents={[]} onField={onField} onSave={noop} onClose={onClose} />;
    const goBack = () => act(async () => screen.getByTestId("one-window").props.onRequestClose());
    const view = await renderIn(draw({}));
    await goBack();
    expect([onClose.mock.calls.length, onField.mock.calls.length]).toEqual([1, 0]);
    await view.rerender(wrap(draw({ asking: true })));
    await goBack();
    expect([onClose.mock.calls.length, onField.mock.calls]).toEqual([1, [[{ asking: false }]]]);
    await view.rerender(wrap(draw({ sending: true })));
    await goBack();
    expect([onClose.mock.calls.length, onField.mock.calls.length]).toEqual([1, 1]);
  });

  it("New schedule: a picker of the form opens over it, in a window of its own", async () => {
    await renderIn(<AddScheduleSheet form={emptyForm("", "UTC")} agents={[{ id: "scout", name: "Scout" }]} onField={noop} onSave={noop} onClose={noop} />);
    await openOptions("Agent");
    expect(count()).toBe(2);
  });

  it("New agent: what it starts from, the form, its model and back", async () => {
    const draw = (ui: NewAgentUi) => (
      <NewAgentSheet ui={ui} roles={fullState(TEMPLATES, NOW_ISO)} engines={{ harnesses: HARNESSES, loading: false }} taken={[]} onUi={noop} onRole={noop} onCreate={noop} onRetryRoles={noop} onClose={noop} />
    );
    await steps([
      [draw(initialNewAgent), "New agent"],
      [draw(blankAgent), "New agent"],
      [draw({ ...blankAgent, step: "model" }), "Model and permissions"],
      [draw({ ...blankAgent, creating: true }), "New agent"],
    ]);
  });

  it("New agent: the model opens at its first step each time", async () => {
    const draw = (ui: NewAgentUi) => (
      <NewAgentSheet ui={ui} roles={fullState(TEMPLATES, NOW_ISO)} engines={{ harnesses: HARNESSES, loading: false }} taken={[]} onUi={noop} onRole={noop} onCreate={noop} onRetryRoles={noop} onClose={noop} />
    );
    const model: NewAgentUi = { ...blankAgent, step: "model" };
    const view = await renderIn(draw(model));
    await press(/Switch harness/);
    expect(title("Harness")).toBeTruthy();
    await press("Done");
    await view.rerender(wrap(draw(blankAgent)));
    await view.rerender(wrap(draw(model)));
    expect(title("Model and permissions")).toBeTruthy();
  });

  it("the filters of a list: the fields, the choices of one and back", async () => {
    const field = (id: string, label: string) => ({ id, label, value: "a", options: [{ value: "a", label: "A" }, { value: "b", label: "B" }], onChange: noop });
    await renderIn(<ChoiceSheet title="Filters" fields={[field("kind", "Kind"), field("sort", "Sort")]} onClose={noop} />);
    const window = windowOf("Filters");
    await press(/Kind/);
    expect(windowOf("Kind") === window).toBe(true);
    await press("B");
    expect(windowOf("Filters") === window).toBe(true);
  });
});

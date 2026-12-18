import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NoticeLine } from "./notice";

afterEach(cleanup);

describe("a notice line", () => {
  it("is one muted line of text", () => {
    render(<NoticeLine>Harness switched to codex</NoticeLine>);
    expect(screen.getByText("Harness switched to codex")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("can carry one action, such as Use as the agent's default", () => {
    const press = vi.fn();
    render(<NoticeLine action={{ label: "Use as the agent's default", onPress: press }}>Harness switched to codex</NoticeLine>);
    fireEvent.click(screen.getByRole("button", { name: "Use as the agent's default" }));
    expect(press).toHaveBeenCalledTimes(1);
  });
});

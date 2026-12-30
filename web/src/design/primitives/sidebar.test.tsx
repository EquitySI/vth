import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Sidebar, SidebarAgent } from "./sidebar";

afterEach(cleanup);

function draw(onWidth: (width: number) => void) {
  return render(
    <Sidebar productName="Vector" width={300} min={200} max={400} step={10} onWidth={onWidth} onHide={() => undefined} foot={null}>
      {null}
    </Sidebar>,
  );
}

describe("the sidebar's edge", () => {
  it("moves the width without a render while dragged and gives it to the state once, on release", () => {
    const onWidth = vi.fn();
    draw(onWidth);
    const edge = screen.getByRole("separator", { name: "Sidebar width" });
    const aside = screen.getByRole("complementary", { name: "Sidebar" });
    edge.setPointerCapture = () => undefined;
    fireEvent.pointerDown(edge, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(edge, { clientX: 340, pointerId: 1 });
    fireEvent.pointerMove(edge, { clientX: 360, pointerId: 1 });
    expect(aside.style.width).toBe("360px");
    expect(onWidth).not.toHaveBeenCalled();
    fireEvent.pointerUp(edge, { pointerId: 1 });
    expect(onWidth).toHaveBeenCalledTimes(1);
    expect(onWidth).toHaveBeenCalledWith(360);
  });

  it("keeps the width between the minimum and the maximum", () => {
    const onWidth = vi.fn();
    draw(onWidth);
    const edge = screen.getByRole("separator", { name: "Sidebar width" });
    edge.setPointerCapture = () => undefined;
    fireEvent.pointerDown(edge, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(edge, { clientX: 900, pointerId: 1 });
    fireEvent.pointerUp(edge, { pointerId: 1 });
    expect(onWidth).toHaveBeenCalledWith(400);
  });

  it("goes back to the state's width when the drag is cancelled", () => {
    const onWidth = vi.fn();
    draw(onWidth);
    const edge = screen.getByRole("separator", { name: "Sidebar width" });
    const aside = screen.getByRole("complementary", { name: "Sidebar" });
    edge.setPointerCapture = () => undefined;
    fireEvent.pointerDown(edge, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(edge, { clientX: 350, pointerId: 1 });
    fireEvent.pointerCancel(edge, { pointerId: 1 });
    expect(aside.style.width).toBe("300px");
    expect(onWidth).not.toHaveBeenCalled();
  });
});

describe("an agent's row", () => {
  const target = { href: "/agents/chief", onPress: () => undefined };

  it("draws its name over its line, and when it last spoke at the end", () => {
    render(
      <ul>
        <SidebarAgent {...target} name="Chief" line="Manages every agent" meta="4m" status={null} current={false} />
      </ul>,
    );
    const row = screen.getByRole("link", { name: /Chief/ });
    expect(row).toHaveTextContent("Manages every agent");
    expect(row).toHaveTextContent("4m");
    expect(row).not.toHaveAttribute("aria-current");
  });

  it("draws the mark it was given, or its picture in place of the mark", () => {
    const art = { style: 3, seed: "Chief", tint: 2, custom: null, picture: null };
    const row = (src?: string) => (
      <ul>
        <SidebarAgent {...target} name="Chief" line="Manages every agent" meta="" status={null} current={false} art={art} src={src} />
      </ul>
    );
    const { container, rerender } = render(row());
    expect(container.querySelector("[data-size='28']")).toHaveAttribute("data-tint", "2");
    expect(container.querySelector("img")).toBeNull();
    rerender(row("data:image/png;base64,aGk="));
    expect(container.querySelector("img")).toHaveAttribute("src", "data:image/png;base64,aGk=");
  });

  it("says in words that it is replying, and marks the open one", () => {
    render(
      <ul>
        <SidebarAgent {...target} name="Chief" line="Replying" meta="" status="replying" current />
      </ul>,
    );
    const row = screen.getByRole("link", { name: /Chief/ });
    expect(row).toHaveTextContent(", replying");
    expect(row).toHaveAttribute("aria-current");
  });
});

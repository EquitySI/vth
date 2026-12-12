import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SidebarBot, SidebarLeaf, SidebarLink } from "./sidebar";

const target = { href: "/x", onPress: () => undefined };

describe("the sidebar rows", () => {
  it("draw no age text when a bot and a chat have none", () => {
    render(
      <ul>
        <SidebarBot {...target} name="Chief" meta="" busy={false} current={false} open onToggle={() => undefined}>
          <SidebarLeaf {...target} icon="home" kind="Chat" title="Home chat" meta="" current={false} />
        </SidebarBot>
      </ul>,
    );
    expect(screen.getByRole("link", { name: /Chief/ })).toHaveTextContent(/^CChief$/);
    expect(screen.getByRole("link", { name: /Home chat/ })).toHaveTextContent(/^Chat: Home chat$/);
  });

  it("draw the age text of a bot and a chat that have one", () => {
    render(
      <ul>
        <SidebarBot {...target} name="Chief" meta="4m" busy={false} current={false} open onToggle={() => undefined}>
          <SidebarLeaf {...target} icon="message" kind="Chat" title="Plan" meta="2h" current={false} />
        </SidebarBot>
      </ul>,
    );
    expect(screen.getByRole("link", { name: /Chief/ })).toHaveTextContent(/^CChief 4m$/);
    expect(screen.getByRole("link", { name: /Plan/ })).toHaveTextContent("Chat: Plan 2h");
  });

  it("mark a link current only when it is told so", () => {
    render(
      <ul>
        <SidebarLink {...target} icon="home" label="Home" current={false} />
        <SidebarLink {...target} icon="calendar" label="Schedules" current="page" />
      </ul>,
    );
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: "Schedules" })).toHaveAttribute("aria-current", "page");
  });
});

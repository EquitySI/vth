import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryRouter, Outlet, RouterProvider, type RouteObject } from "react-router-dom";
import { I18nProvider, LOCALE_KEY } from "../../lib/i18n";
import { withNotFound } from "./routes";

function Boom(): never {
  throw new Error("secret internal failure at Stack.frame (file.ts:1:1)");
}

const table: RouteObject[] = [
  {
    element: (
      <div>
        <nav aria-label="Main navigation">sidebar</nav>
        <Outlet />
      </div>
    ),
    children: [
      { path: "/", element: <h1>Home screen</h1> },
      { path: "/research/runs/:id", element: <h1>Run screen</h1> },
      { path: "/boom", element: <Boom /> },
    ],
  },
];

const open = (address: string) => {
  const router = createMemoryRouter(withNotFound(table), { initialEntries: [address] });
  render(
    <I18nProvider>
      <RouterProvider router={router} />
    </I18nProvider>,
  );
  return router;
};

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("the not-found screen", () => {
  it.each(["/no-such-page", "/orders", "/positions", "/logs", "/jobs", "/settings/data", "/research/runs/a/b/c"])("answers %s with a link home", (address) => {
    const router = open(address);
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByText("There is nothing at this address")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    const home = screen.getByRole("link", { name: "Go to Home" });
    expect(home).toHaveAttribute("href", "/");
    fireEvent.click(home);
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByRole("heading", { name: "Home screen" })).toBeInTheDocument();
  });

  it("leaves the screens that exist as they are", () => {
    open("/research/runs/abc");
    expect(screen.getByRole("heading", { name: "Run screen" })).toBeInTheDocument();
    expect(screen.queryByText("Page not found")).not.toBeInTheDocument();
  });

  it("speaks Vietnamese when the language is Vietnamese", () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    open("/no-such-page");
    expect(screen.getByRole("heading", { level: 1, name: "Không tìm thấy trang" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Về Trang chủ" })).toHaveAttribute("href", "/");
  });
});

describe("the error screen of a route", () => {
  it("shows a short line and the way home, with no stack and no developer text", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const router = open("/boom");
    expect(screen.getByRole("heading", { level: 1, name: "Something went wrong" })).toBeInTheDocument();
    expect(screen.getByText("This page could not be shown")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/secret internal failure|Stack\.frame|Unexpected Application Error|Hey developer|ErrorBoundary|errorElement/);
    fireEvent.click(screen.getByRole("link", { name: "Go to Home" }));
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByRole("heading", { name: "Home screen" })).toBeInTheDocument();
  });

  it("speaks Vietnamese when the language is Vietnamese", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    localStorage.setItem(LOCALE_KEY, "vi");
    open("/boom");
    expect(screen.getByRole("heading", { level: 1, name: "Đã xảy ra lỗi" })).toBeInTheDocument();
  });

  it("catches a throw of the layout itself, above the sidebar", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const broken: RouteObject[] = [{ element: <Boom />, children: [{ path: "/", element: <h1>Home screen</h1> }] }];
    const router = createMemoryRouter(withNotFound(broken), { initialEntries: ["/"] });
    render(
      <I18nProvider>
        <RouterProvider router={router} />
      </I18nProvider>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Something went wrong" })).toBeInTheDocument();
  });
});

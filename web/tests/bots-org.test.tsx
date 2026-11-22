import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { setTransport, type Transport } from "../src/api/transport";
import { Bots } from "../src/pages/Bots";
import {
  FIXTURE_BOTS_LIST,
  FIXTURE_BOTS_LIST_ONLY_FATHER,
  FIXTURE_DEPARTMENTS_LIST,
  FIXTURE_DEPARTMENTS_LIST_EMPTY,
} from "./fixtures/bots";

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 0,
      },
    },
  });
}

const seen: string[][] = [];

function fakeTransport(
  botsData: unknown = FIXTURE_BOTS_LIST,
  deptsData: unknown = FIXTURE_DEPARTMENTS_LIST,
): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      if (argv[0] === "bots" && argv[1] === "list") {
        return { ok: true, schema: "vt.bots.list.v1", data: botsData };
      }
      if (argv[0] === "departments" && argv[1] === "list") {
        return { ok: true, schema: "vt.departments.list.v1", data: deptsData };
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream() {
      throw new Error("not implemented");
    },
  };
}

afterEach(() => {
  seen.length = 0;
  setTransport(null);
});

describe("Bots org view page", () => {
  it("renders the chief of staff first without destructive actions", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    // Wait for bots to load
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Chief of staff", level: 2 })).toBeInTheDocument();
    });

    const fatherCard = screen.getByTestId("father-card");
    expect(fatherCard).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Chief of staff" })).toBe(fatherCard);
    expect(fatherCard).toHaveTextContent("Manages every bot, department and schedule");

    // Chat button exists
    const chatBtn = screen.getByRole("link", { name: /Chat with the chief of staff/i });
    expect(chatBtn).toBeInTheDocument();
    expect(chatBtn).toHaveAttribute("href", "/bots/father");

    // Destructive actions (Delete, Disable, Move) MUST NOT be present on the chief's card
    expect(fatherCard).not.toHaveTextContent("Delete");
    expect(fatherCard).not.toHaveTextContent("Disable");
    expect(fatherCard).not.toHaveTextContent("Move");
  });

  it("renders departments in order with head first and unassigned last", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("department-card-research")).toBeInTheDocument();
    });

    // Check department cards in order
    const researchCard = screen.getByTestId("department-card-research");
    const opsCard = screen.getByTestId("department-card-ops");
    const unassignedCard = screen.getByTestId("department-card-unassigned");

    expect(researchCard).toBeInTheDocument();
    expect(opsCard).toBeInTheDocument();
    expect(unassignedCard).toBeInTheDocument();

    // Verify ordering in document: Father first, then Research, Ops, then No department last
    expect(researchCard.compareDocumentPosition(opsCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(opsCard.compareDocumentPosition(unassignedCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // In Research department, head (analyst) is first with Head badge
    const memberRows = researchCard.querySelectorAll("li[data-testid]");
    expect(memberRows.length).toBe(2);
    expect(memberRows[0]).toHaveTextContent("Analyst");
    expect(memberRows[0]).toHaveTextContent("Head");
    expect(memberRows[1]).toHaveTextContent("Scout");
    expect(memberRows[1]).not.toHaveTextContent("Head");

    // Unassigned card lists helper bot
    const unassignedRows = unassignedCard.querySelectorAll("li[data-testid]");
    expect(unassignedRows.length).toBe(1);
    expect(unassignedRows[0]).toHaveTextContent("Helper");
  });

  it("renders empty state when only Father exists", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST_ONLY_FATHER, FIXTURE_DEPARTMENTS_LIST_EMPTY));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("No other bots yet. Ask the chief of staff to create one, or use New bot.")).toBeInTheDocument();
    });
  });

  it("renders error state with errorText and Retry button", async () => {
    setTransport({
      async run() {
        return {
          ok: false,
          schema: "vt.error.v1",
          error: { code: "CONFIG_ERROR", message: "Failed to load bots configuration" },
        };
      },
      stream() {
        throw new Error("not implemented");
      },
    });

    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Failed to load bots configuration")).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole("button", { name: "Retry" });
    expect(retryBtn).toBeInTheDocument();
  });

  it("validates bot id live in New bot dialog", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "New bot" })).toBeInTheDocument();
    });

    // Open New bot dialog
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));

    expect(screen.getByRole("heading", { name: "New bot" })).toBeInTheDocument();
    const idInput = screen.getByPlaceholderText("e.g. analyst-2");
    const nameInput = screen.getByPlaceholderText("e.g. Analyst 2");
    const createBtn = screen.getByRole("button", { name: "Create bot" });

    // Initially create is disabled (id is empty)
    expect(createBtn).toBeDisabled();

    // Invalid id: starts with a digit
    fireEvent.change(idInput, { target: { value: "1bad" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID must start with a lowercase letter");
    expect(createBtn).toBeDisabled();

    // Invalid id: uppercase letter
    fireEvent.change(idInput, { target: { value: "Bad" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID must start with a lowercase letter");
    expect(createBtn).toBeDisabled();

    // Invalid id: ends with hyphen
    fireEvent.change(idInput, { target: { value: "bad-" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID must not end with a hyphen");
    expect(createBtn).toBeDisabled();

    // Invalid id: consecutive hyphens
    fireEvent.change(idInput, { target: { value: "bad--bot" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID must not contain consecutive hyphens");
    expect(createBtn).toBeDisabled();

    // Reserved id: father
    fireEvent.change(idInput, { target: { value: "father" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID 'father' is reserved");
    expect(createBtn).toBeDisabled();

    // Reserved id: admin
    fireEvent.change(idInput, { target: { value: "admin" } });
    expect(screen.getByRole("alert")).toHaveTextContent("ID 'admin' is reserved");
    expect(createBtn).toBeDisabled();

    // Valid id: trader-desk
    fireEvent.change(idInput, { target: { value: "trader-desk" } });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(createBtn).not.toBeDisabled();

    // Name should be auto-prefilled
    expect(nameInput).toHaveValue("Trader desk");
  });

  it("opens the Make head dialog from the row menu and saves the head", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("department-card-research")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Make head" }));

    expect(screen.getByTestId("make-head-dialog")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Make Scout the head of Research?" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Scout will manage the bots of Research: read and change their instructions/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/A head cannot touch other departments or the chief of staff/),
    ).toBeInTheDocument();
    expect(screen.getByText("Analyst stops being the head.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Make head" }));

    await waitFor(() => {
      expect(screen.queryByTestId("make-head-dialog")).not.toBeInTheDocument();
    });
    expect(seen).toContainEqual(["departments", "edit", "--head", "scout", "--", "research"]);
  });

  it("opens the Clear head dialog from the row menu", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("department-card-research")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Actions for Analyst" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Clear head" }));

    expect(screen.getByTestId("make-head-dialog")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Stop Analyst being the head of Research?" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Analyst keeps its own data and chats but can no longer manage the other bots of Research\./,
      ),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear head" }));

    await waitFor(() => {
      expect(screen.queryByTestId("make-head-dialog")).not.toBeInTheDocument();
    });
    expect(seen).toContainEqual(["departments", "edit", "--clear-head", "--", "research"]);
  });

  it("manages a department from the card menu", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("department-card-research")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Actions for Research" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Manage" }));

    expect(screen.getByTestId("manage-department-research")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Manage Research" })).toBeInTheDocument();

    const headSelect = screen.getByLabelText("Head");
    expect(headSelect).toHaveValue("analyst");
    expect(screen.getByRole("link", { name: "Chat with the head" })).toHaveAttribute(
      "href",
      "/bots/analyst?tab=chat",
    );
    expect(screen.getByRole("link", { name: "Schedules of this department" })).toHaveAttribute(
      "href",
      "/bots/schedules?department=research",
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.change(headSelect, { target: { value: "scout" } });

    expect(
      screen.getByRole("heading", { name: "Make Scout the head of Research?" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Analyst stops being the head.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Chat with the head" })).toHaveAttribute(
      "href",
      "/bots/scout?tab=chat",
    );

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByTestId("manage-department-research")).not.toBeInTheDocument();
    });
    expect(seen).toContainEqual(["departments", "edit", "--head", "scout", "--", "research"]);
  });

  it("shows the Clear head text in the Manage dialog when No head is chosen", async () => {
    setTransport(fakeTransport(FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST));
    const qc = createTestQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("department-card-research")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Actions for Research" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Manage" }));

    fireEvent.change(screen.getByLabelText("Head"), { target: { value: "" } });

    expect(
      screen.getByRole("heading", { name: "Stop Analyst being the head of Research?" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Analyst keeps its own data and chats but can no longer manage the other bots of Research\./,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Chat with the head" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByTestId("manage-department-research")).not.toBeInTheDocument();
    });
    expect(seen).toContainEqual(["departments", "edit", "--clear-head", "--", "research"]);
  });
});

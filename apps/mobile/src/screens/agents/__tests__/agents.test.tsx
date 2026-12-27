import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { button, noButton, open, press, pressTwice, settle, switchTo, toggle, type, wait } from "./app";
import { textOf } from "../../shared/__tests__/states";
import { CHIEF, template, world, type World } from "./world";

// The Agents place as a person uses it, over a computer in memory: New agent, Build your team, and what an agent's page
// changes. Each test reads what went out to the computer and what is there after it.

let pc: World;

beforeEach(() => {
  jest.useFakeTimers();
  pc = world();
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

const names = () => pc.bots.map((bot) => bot.name);

describe("New agent", () => {
  const fill = async (name: string) => {
    await open(pc, "/agents");
    await press("New agent");
    await press(/^Blank agent/);
    await type("Name", name);
  };

  it("PHA-R1 one tap on Create makes one agent and opens its page", async () => {
    const { gone } = await openAndFill("Macro reader");
    await press("Create");
    expect(pc.commands()).toEqual(["bots create --name Macro reader"]);
    expect(names().filter((name) => name === "Macro reader")).toHaveLength(1);
    expect(gone.at(-1)).toBe("/agents/macro-reader?tab=chats&created=1");
    expect(screen.getByText("Macro reader is ready")).toBeTruthy();
  });

  it("PHA-R1 two quick taps on Create make one agent", async () => {
    await fill("Macro reader");
    await pressTwice(button("Create"));
    expect(pc.changes()).toHaveLength(1);
    expect(names().filter((name) => name === "Macro reader")).toHaveLength(1);
  });

  it("PHA-R1 a connection that drops: Create is not sent again by itself, and the list is read again", async () => {
    pc.breaks = () => "lost-before";
    await fill("Macro reader");
    const read = pc.sent.length;
    await press("Create");
    await wait(60_000);
    expect(pc.changes()).toHaveLength(1);
    expect(pc.sent.slice(read).filter(({ argv }) => argv.join(" ") === "bots list").length).toBeGreaterThan(1);
    expect(screen.getByText("Not confirmed")).toBeTruthy();
    expect(names()).not.toContain("Macro reader");
  });

  it("finds the agent whose answer was lost, and asks for no second one", async () => {
    pc.breaks = () => "lost-after";
    const { gone } = await openAndFill("Macro reader");
    await press("Create");
    expect(pc.changes()).toHaveLength(1);
    expect(gone.at(-1)).toBe("/agents/macro-reader?tab=chats&created=1");
  });

  it("starts from a role, whose name, words and model it takes", async () => {
    await open(pc, "/agents?new=1");
    await press(/^Quant researcher/);
    expect(screen.getByLabelText("Name").props.value).toBe("Quant researcher");
    await press("Create");
    expect(pc.commands()).toEqual(["bots create --name Quant researcher --description Does the work of the quant researcher. --harness claude --model sonnet --template quant-researcher"]);
  });

  it("says what is wrong before anything is sent: no name, a hyphen, a name that is taken", async () => {
    await fill("");
    await press("Create");
    expect(screen.getByText("Give the agent a name.")).toBeTruthy();
    await type("Name", "-v");
    expect(screen.getByText("Start with a letter or a digit, not with a hyphen.")).toBeTruthy();
    await type("Name", "scout");
    expect(screen.getByText("An agent with this name already exists. Pick another name.")).toBeTruthy();
    await press("Create");
    expect(pc.changes()).toEqual([]);
  });

  it("keeps what was typed when the computer refuses", async () => {
    pc.breaks = () => "refused";
    await fill("Macro reader");
    await press("Create");
    expect(screen.getByText("The computer said no.")).toBeTruthy();
    expect(screen.getByLabelText("Name").props.value).toBe("Macro reader");
    pc.breaks = () => null;
    await press("Try again");
    expect(names()).toContain("Macro reader");
  });

  it("an older vth says how to get it", async () => {
    pc.answers.set("bots create", () => {
      throw new RemoteError("FORBIDDEN_COMMAND", "not allowed", 403);
    });
    await fill("Macro reader");
    await press("Create");
    expect(screen.getByText("Update vth on the computer to do this from here.")).toBeTruthy();
  });

  async function openAndFill(name: string) {
    const opened = await open(pc, "/agents?new=1");
    await press(/^Blank agent/);
    await type("Name", name);
    return opened;
  }
});

describe("Build your team", () => {
  beforeEach(() => {
    pc = world({ bots: [CHIEF], templates: [template("quant-researcher"), template("risk-manager"), template("backtester")] });
  });

  it("stands in place of the list while there is only the chief of staff", async () => {
    await open(pc, "/agents");
    expect(screen.getByText("Build your team")).toBeTruthy();
    expect(button("Hire the whole team")).toBeTruthy();
  });

  it("a team of three with one that is refused: it is named, and Try again asks for it alone", async () => {
    pc.breaks = (argv) => (argv.includes("risk-manager") ? "refused" : null);
    await open(pc, "/agents");
    await press("Hire the whole team");
    expect(pc.changes()).toEqual([]);
    await press("Hire 3 agents");
    expect(pc.commands()).toEqual(["bots create --template quant-researcher", "bots create --template risk-manager", "bots create --template backtester"]);
    expect(screen.getByText("Not everyone was hired")).toBeTruthy();
    expect(screen.getByText("Hired 2, 1 failed")).toBeTruthy();
    expect(screen.getByText("The computer said no.")).toBeTruthy();
    pc.breaks = () => null;
    await press("Try again");
    expect(pc.commands().slice(3)).toEqual(["bots create --template risk-manager"]);
    expect(names().sort()).toEqual(["Backtester", "Chief of staff", "Quant researcher", "Risk manager"]);
    await press("Open the team");
    expect(button(/^Risk manager/)).toBeTruthy();
  });

  it("hires the picked ones, and two quick taps hire them once", async () => {
    await open(pc, "/agents");
    await press("Pick one");
    await fireEvent.press(screen.getByRole("checkbox", { name: /^Backtester/ }));
    await press("Hire 1");
    await pressTwice(button("Hire 1 agent"));
    expect(pc.commands()).toEqual(["bots create --template backtester"]);
  });
});

describe("an agent's page", () => {
  const at = (id = "scout", tab = "settings") => open(pc, `/agents/${id}?tab=${tab}`);

  it("PHA-R2 Delete asks and says what goes, then sends one call without --purge", async () => {
    const { gone } = await at();
    await press(/^Delete/);
    expect(screen.getByText("Delete Scout?")).toBeTruthy();
    expect(screen.getByText("It goes to the trash of workstation with its 2 schedules, which stop.")).toBeTruthy();
    expect(pc.changes()).toEqual([]);
    await pressTwice(button("Delete"));
    expect(pc.commands()).toEqual(["bots delete -- scout"]);
    expect(gone.at(-1)).toBe("/agents");
    expect(noButton(/^Scout/)).toBeNull();
  });

  it("PHA-R2 Cancel sends nothing", async () => {
    await at();
    await press(/^Delete/);
    await press("Cancel");
    await wait(60_000);
    expect(pc.changes()).toEqual([]);
    expect(screen.queryByText("Delete Scout?")).toBeNull();
  });

  it("PHA-R2 the chief of staff has no Delete", async () => {
    await at("father");
    expect(screen.getByText("Where it runs")).toBeTruthy();
    expect(noButton(/^Delete/)).toBeNull();
  });

  it("PHA-R2 while the agent works Delete is off", async () => {
    pc.bots = pc.bots.map((bot) => ({ ...bot, replying: bot.id === "scout" }));
    await at();
    expect(button(/^Delete/).props.accessibilityState).toMatchObject({ disabled: true });
    await press(/^Delete/);
    expect(screen.queryByText("Delete Scout?")).toBeNull();
  });

  it("after a lost answer an agent that is gone was deleted, and one that is there is not deleted again", async () => {
    pc.breaks = () => "lost-after";
    const { gone } = await at();
    await press(/^Delete/);
    await press("Delete");
    expect(gone.at(-1)).toBe("/agents");
    await cleanup();
    pc = world();
    pc.breaks = () => "lost-before";
    await at();
    await press(/^Delete/);
    await press("Delete");
    await wait(60_000);
    expect(pc.changes()).toHaveLength(1);
    expect(screen.getByText(/^The computer did not confirm it\./)).toBeTruthy();
  });

  it("the switch Active stands at its new side at once, and goes back when the computer refuses", async () => {
    pc.held.match = (argv) => argv[1] === "disable";
    await at();
    await fireEvent.press(toggle("Active"));
    expect(toggle("Active").props.accessibilityState).toMatchObject({ checked: false });
    pc.breaks = () => "refused";
    pc.held.release();
    await settle();
    expect(toggle("Active").props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByText("The computer said no.")).toBeTruthy();
  });

  it("Edit sends only what was changed", async () => {
    await at();
    await press("Edit agent");
    await type("What it does", "Reads the macro news.");
    await press("Save");
    expect(pc.commands()).toEqual(["bots edit --description Reads the macro news. -- scout"]);
    expect(screen.getByText("Reads the macro news.")).toBeTruthy();
  });

  it("a model is saved when it is chosen", async () => {
    await at();
    await press(/^Model/);
    await press(/^Opus/);
    expect(pc.changes()).toHaveLength(1);
    expect(pc.commands()[0]).toContain("--model opus");
    expect(pc.bots.find((bot) => bot.id === "scout")?.harness.model).toBe("opus");
  });

  it("Permissions say that they are not available yet and cannot be pressed", async () => {
    await at();
    expect(screen.getByText("Not available yet")).toBeTruthy();
    expect(noButton(/^Permissions/)).toBeNull();
  });

  it("Renew Home asks, and renews the Home that was there", async () => {
    await at("scout", "chats");
    await press("Agent actions");
    await fireEvent.press(screen.getByRole("menuitem", { name: /^Renew Home/ }));
    expect(pc.changes()).toEqual([]);
    await pressTwice(button("Renew Home"));
    expect(pc.commands()).toEqual(["chat sessions renew --bot scout --if-home s_home"]);
    expect(screen.getByText("Home was renewed")).toBeTruthy();
  });

  it("the row of Settings counts the skills as their page does, also after one is switched off", async () => {
    await at("scout", "settings");
    expect(textOf(button(/^Skills/))).toContain("2 of 4 on");
    await press(/^Skills/);
    expect(screen.getByText("2 of 4 skills on")).toBeTruthy();
    await fireEvent.press(toggle("platform-help"));
    await settle();
    expect(screen.getByText("1 of 4 skills on")).toBeTruthy();
    await press("Settings");
    expect(textOf(button(/^Skills/))).toContain("1 of 4 on");
  });

  it("a skill is switched with one call, and its text can be read", async () => {
    await at("scout", "skills");
    await fireEvent.press(toggle("platform-help"));
    await settle();
    expect(pc.commands()).toEqual(["bots skills disable -- scout platform-help"]);
    expect(toggle("platform-help").props.accessibilityState).toMatchObject({ checked: false });
    expect(toggle("broken-notes").props.accessibilityState).toMatchObject({ disabled: true });
    await press(/^platform-help/);
    expect(screen.getByText(/Read the fees of the week/)).toBeTruthy();
    expect(screen.queryByText(/^name: /)).toBeNull();
  });

  it("a skill whose switch is refused goes back", async () => {
    pc.breaks = () => "refused";
    await at("scout", "skills");
    await fireEvent.press(toggle("platform-help"));
    await settle();
    expect(toggle("platform-help").props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByText("The computer said no.")).toBeTruthy();
  });

  it.each(["father", "lead"])("%s: no New schedule, and its soul is only read here", async (id) => {
    await at(id, "schedules");
    expect(noButton("New schedule")).toBeNull();
    expect(screen.getByText("Set this on the computer.")).toBeTruthy();
    await cleanup();
    await at(id, "soul");
    expect(screen.queryByLabelText("Who it is and how it speaks")).toBeNull();
    expect(screen.getByText("Set this on the computer.")).toBeTruthy();
  });

  it("an agent the app did not know to be locked: the computer's no says where it is set", async () => {
    pc.answers.set("bots soul set", () => {
      throw new RemoteError("FORBIDDEN_COMMAND", "not from a phone", 403, { reason: "agent" });
    });
    await at("scout", "soul");
    await type("Who it is and how it speaks", "Short words.");
    await press("Save");
    expect(screen.getByText("Set this on the computer.")).toBeTruthy();
  });

  it("an agent and Back: a page of the settings leads to them, the agent to the list", async () => {
    const { gone } = await at("scout", "memory");
    await press(/Settings/);
    expect(gone.at(-1)).toBe("/agents/scout?tab=settings");
    await press(/^Agents|^Back/);
    expect(gone.at(-1)).toBe("/agents");
    expect(button("New agent")).toBeTruthy();
  });

  it("an agent that is gone says so in words, without its id", async () => {
    await open(pc, "/agents/nobody");
    expect(screen.getByText("It is not on the computer any more.")).toBeTruthy();
  });

  it.each(["chats", "settings"] as const)("a tap on an agent opens its %s when the person chose that, and the address says so", async (agentView) => {
    const { gone } = await open(pc, "/agents", { prefs: { agentView } });
    await press(/^Scout/);
    expect(gone.at(-1)).toBe(`/agents/scout?tab=${agentView}`);
    expect(screen.queryByRole("switch", { name: /^Active/ }) !== null).toBe(agentView === "settings");
  });

  it.each(["chats", "settings"] as const)("an address without a page opens its %s too", async (agentView) => {
    await open(pc, "/agents/scout", { prefs: { agentView } });
    expect(screen.queryByRole("switch", { name: /^Active/ }) !== null).toBe(agentView === "settings");
  });

  it("opens an agent beside the list on a tablet", async () => {
    await open(pc, "/agents/scout?tab=chats", { width: 820 });
    expect(button(/^New chat/)).toBeTruthy();
    expect(button("New agent")).toBeTruthy();
    expect(button(/^Research lead/)).toBeTruthy();
  });
});

describe("the soul", () => {
  const FIELD = "Who it is and how it speaks";
  const edit = async (text = "Short words.") => {
    await open(pc, "/agents/scout?tab=soul");
    await type(FIELD, text);
  };

  it("PHA-R4 unchanged on the computer: saved over the version that was read", async () => {
    await edit();
    await pressTwice(button("Save"));
    expect(pc.changes()).toHaveLength(1);
    expect(pc.souls.get("scout")).toBe("Short words.");
    expect(screen.getByText("Saved")).toBeTruthy();
  });

  it("PHA-R4 changed on the computer: nothing is written before the choice", async () => {
    await edit();
    pc.souls.set("scout", "Written at the desk.");
    await press("Save");
    expect(screen.getByText("Changed on the computer")).toBeTruthy();
    expect(pc.souls.get("scout")).toBe("Written at the desk.");
    expect(noButton("Save")).toBeNull();
    await press("Overwrite");
    expect(pc.souls.get("scout")).toBe("Short words.");
  });

  it("PHA-R4 Reload shows what is there and drops what was typed", async () => {
    await edit();
    pc.souls.set("scout", "Written at the desk.");
    await press("Save");
    await press("Reload");
    expect(screen.getByLabelText(FIELD).props.value).toBe("Written at the desk.");
    expect(pc.souls.get("scout")).toBe("Written at the desk.");
  });

  it("PHA-R4 a text that was typed before another page of the agent was opened keeps its version", async () => {
    await edit();
    await press(/Settings/);
    pc.souls.set("scout", "Written at the desk.");
    await press(/^Soul/);
    expect(screen.getByLabelText(FIELD).props.value).toBe("Short words.");
    await press("Save");
    expect(screen.getByText("Changed on the computer")).toBeTruthy();
    expect(pc.souls.get("scout")).toBe("Written at the desk.");
  });

  it("keeps the field, with its focus, while the bar comes, and after Discard and Save", async () => {
    await open(pc, "/agents/scout?tab=soul");
    const field = screen.getByLabelText(FIELD);
    const read = field.props.value;
    const isKept = () => {
      // As a truth value: a failure would print the whole element.
      expect(screen.getByLabelText(FIELD) === field).toBe(true);
      expect(field.props.editable).toBe(true);
    };
    await type(FIELD, "Short");
    expect(button("Save")).toBeTruthy();
    isKept();
    await type(FIELD, "Short words.");
    await press("Discard");
    expect(noButton("Save")).toBeNull();
    isKept();
    expect(field.props.value).toBe(read);

    await type(FIELD, "Short words.");
    pc.held.match = (argv) => argv.join(" ").startsWith("bots soul set");
    await press("Save");
    isKept();
    pc.held.release();
    await settle();
    expect(screen.getByText("Saved")).toBeTruthy();
    isKept();
  });

  it("keeps the words that were typed while a save was on its way", async () => {
    await edit("Short");
    pc.held.match = (argv) => argv.join(" ").startsWith("bots soul set");
    await press("Save");
    await type(FIELD, "Short words.");
    pc.held.match = null;
    pc.held.release();
    await settle();
    expect(pc.souls.get("scout")).toBe("Short");
    expect(screen.getByLabelText(FIELD).props.value).toBe("Short words.");
    await press("Save");
    expect(pc.souls.get("scout")).toBe("Short words.");
    expect(pc.changes()).toHaveLength(2);
  });

  it("a soul over 16,384 bytes cannot be saved", async () => {
    await edit("ă".repeat(8_193));
    expect(screen.getByText(/It is over its limit by/)).toBeTruthy();
    expect(button("Save").props.accessibilityState).toMatchObject({ disabled: true });
  });
});

describe("two computers with an agent of the same name", () => {
  let other: World;
  beforeEach(() => {
    other = world();
  });

  it("PHA-R5 a question that was open when the person switched is gone, and nothing went out", async () => {
    await open(pc, "/agents/scout?tab=settings");
    await press(/^Delete/);
    await switchTo(other, "laptop");
    expect(screen.queryByText("Delete Scout?")).toBeNull();
    await press(/^Delete/);
    expect(screen.getByText("It goes to the trash of laptop with its 2 schedules, which stop.")).toBeTruthy();
    expect([...pc.changes(), ...other.changes()]).toEqual([]);
  });

  it("PHA-R5 Delete on the first computer's agent goes to the first one, also when the person switches meanwhile", async () => {
    pc.held.match = (argv) => argv[1] === "delete";
    const { gone } = await open(pc, "/agents/scout?tab=settings");
    await press(/^Delete/);
    await press("Delete");
    await switchTo(other, "laptop");
    pc.held.release();
    await settle();
    expect(pc.bots.some((bot) => bot.id === "scout")).toBe(false);
    // The other computer's agent stays open.
    expect(gone).toEqual([]);
    expect(pc.commands()).toEqual(["bots delete -- scout"]);
    expect(other.changes()).toEqual([]);
    expect(other.bots.some((bot) => bot.id === "scout")).toBe(true);
  });

  it("PHA-R5 a team that is being hired is not hired on the other computer", async () => {
    pc = world({ bots: [CHIEF], templates: [template("quant-researcher"), template("backtester")] });
    pc.held.match = (argv) => argv[1] === "create";
    await open(pc, "/agents");
    await press("Hire the whole team");
    await press("Hire 2 agents");
    await switchTo(other, "laptop");
    pc.held.release();
    await settle();
    expect(pc.commands()).toEqual(["bots create --template quant-researcher"]);
    expect(other.changes()).toEqual([]);
  });
});

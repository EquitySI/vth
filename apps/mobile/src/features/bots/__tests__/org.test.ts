import { buildOrgSections } from "../org";
import {
  mockFatherBot,
  mockAnalystBot,
  mockScoutBot,
  mockHelperBot,
  mockResearchDept,
  mockOpsDept,
} from "./fixtures";

describe("buildOrgSections (Spec 31 Section 9.2)", () => {
  it("builds Father section first, then departments with head first, then unassigned", () => {
    const bots = [mockFatherBot, mockAnalystBot, mockScoutBot, mockHelperBot];
    const departments = [mockResearchDept, mockOpsDept];
    const unassigned = ["helper"];

    const result = buildOrgSections(bots, departments, unassigned);

    expect(result.otherBotsCount).toBe(3);
    expect(result.fatherBot).toEqual(mockFatherBot);
    expect(result.sections).toHaveLength(4); // Father, Research, Ops, No department

    // Section 1: Father
    expect(result.sections[0]).toEqual({
      type: "father",
      title: "Chief of staff",
      data: [mockFatherBot],
    });

    // Section 2: Research department (analyst is head, scout is member)
    expect(result.sections[1].title).toBe("Research");
    expect(result.sections[1].subtitle).toBe("Ideas and backtests.");
    expect(result.sections[1].data).toHaveLength(2);
    expect(result.sections[1].data[0].id).toBe("analyst");
    expect(result.sections[1].data[0].is_head).toBe(true);
    expect(result.sections[1].data[1].id).toBe("scout");
    expect(result.sections[1].data[1].is_head).toBe(false);

    // Section 3: Operations department (empty)
    expect(result.sections[2].title).toBe("Operations");
    expect(result.sections[2].data).toHaveLength(0);

    // Section 4: No department (helper)
    expect(result.sections[3].title).toBe("No department");
    expect(result.sections[3].data).toHaveLength(1);
    expect(result.sections[3].data[0].id).toBe("helper");
  });

  it("handles empty bots besides Father", () => {
    const result = buildOrgSections([mockFatherBot], []);
    expect(result.otherBotsCount).toBe(0);
    expect(result.fatherBot).toEqual(mockFatherBot);
    expect(result.sections).toHaveLength(1);
    expect(result.sections[0].type).toBe("father");
  });

  it("places head first even if head is not first in members array", () => {
    const deptWithHeadSecond = {
      ...mockResearchDept,
      members: ["scout", "analyst"],
      head: "analyst",
    };
    const result = buildOrgSections(
      [mockFatherBot, mockAnalystBot, mockScoutBot],
      [deptWithHeadSecond],
      []
    );

    const researchSection = result.sections.find((s) => s.title === "Research");
    expect(researchSection).toBeDefined();
    expect(researchSection!.data[0].id).toBe("analyst");
    expect(researchSection!.data[0].is_head).toBe(true);
    expect(researchSection!.data[1].id).toBe("scout");
    expect(researchSection!.data[1].is_head).toBe(false);
  });

  it("omits 'No department' section if there are no unassigned bots", () => {
    const result = buildOrgSections(
      [mockFatherBot, mockAnalystBot, mockScoutBot],
      [mockResearchDept],
      []
    );

    const unassignedSection = result.sections.find((s) => s.type === "unassigned");
    expect(unassignedSection).toBeUndefined();
  });
});

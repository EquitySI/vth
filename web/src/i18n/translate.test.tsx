import { act, cleanup, render, screen } from "@testing-library/react";
import { Button, Code, Text } from "../design/primitives";
import { LanguageProvider, useLang } from "./context";
import { translate } from "./translate";
import { areas } from "./vi";

describe("translate", () => {
  it("keeps English as it is and anything the catalog does not have", () => {
    expect(translate("Cancel", "en")).toBe("Cancel");
    expect(translate("mom_20 is a name", "vi")).toBe("mom_20 is a name");
  });

  it("takes an exact entry and keeps the space around it", () => {
    expect(translate(" Cancel ", "vi")).toBe(" Hủy ");
  });

  it("fills a pattern's holes, translating the ones the catalog has", () => {
    expect(translate("Remove Settings", "vi")).toBe("Gỡ Cài đặt");
    expect(translate("Remove mom_20", "vi")).toBe("Gỡ mom_20");
    expect(translate("3 of 7", "vi")).toBe("3/7");
  });

  it("lets {n} take only numbers and a hole never take prose", () => {
    expect(translate("Chief of staff", "vi")).toBe("Chief of staff");
    expect(translate("Remove the thing nobody listed", "vi")).toBe("Remove the thing nobody listed");
  });

  it("has one translation for a text, whichever files hold it", () => {
    const seen = new Map<string, string>();
    const clashes: string[] = [];
    for (const [area, entries] of Object.entries(areas)) {
      for (const [key, value] of Object.entries(entries)) {
        if (seen.has(key) && seen.get(key) !== value) {
          clashes.push(`${area}: ${key}`);
        }
        seen.set(key, value);
      }
    }
    expect(clashes).toEqual([]);
  });
});

describe("what the primitives show", () => {
  afterEach(cleanup);

  it("is translated: text, names and parts joined, but not code", () => {
    let change: (lang: "en" | "vi") => void = () => undefined;
    function Chooser() {
      change = useLang().setLang;
      return null;
    }
    render(
      <LanguageProvider initial="vi">
        <Chooser />
        <Button label="Cancel" context="mom_20" onPress={() => undefined} />
        <Text>
          {3} of {7}
        </Text>
        <Code label="Sign-in command">Cancel</Code>
      </LanguageProvider>,
    );
    const button = screen.getByRole("button", { name: "Hủy mom_20" });
    expect(button).toHaveTextContent("Hủy");
    expect(screen.getByText("3/7")).toBeInTheDocument();
    // A code block keeps its text and still has its name in the language.
    expect(screen.getByLabelText("Lệnh đăng nhập")).toHaveTextContent("Cancel");
    act(() => change("en"));
    // The same element, not a new one: changing the language loses no state.
    expect(screen.getByRole("button", { name: "Cancel mom_20" })).toBe(button);
    expect(window.localStorage.getItem("design.lang")).toBe("en");
  });
});

import { render, screen } from "@testing-library/react-native";
import { Text, TextInput, View } from "react-native";
import { I18nProvider } from "../../../i18n";
import { useT } from "../context";

function Said({ words }: { words: string[] }) {
  const t = useT();
  return <Text>{t("Open {} on {}", ...words)}</Text>;
}

describe("the catalog lookup in the JSX factory", () => {
  it("keeps English as it is", async () => {
    await render(
      <I18nProvider initialLocale="en">
        <Text>Cancel</Text>
      </I18nProvider>,
    );
    expect(screen.getByText("Cancel")).toBeTruthy();
  });

  it("shows a catalog text in Vietnamese when the app's locale is vi", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <Text>Cancel</Text>
      </I18nProvider>,
    );
    expect(screen.getByText("Hủy")).toBeTruthy();
    expect(screen.queryByText("Cancel")).toBeNull();
  });

  it("leaves a text the catalog lacks as it is", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <Text>mom_20 is a name</Text>
      </I18nProvider>,
    );
    expect(screen.getByText("mom_20 is a name")).toBeTruthy();
  });

  it("translates the names a screen reader and a placeholder read, but not a typed value", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <View accessibilityLabel="Cancel" testID="v" />
        <TextInput placeholder="Cancel" value="Cancel" onChangeText={() => undefined} />
      </I18nProvider>,
    );
    expect(screen.getByTestId("v").props.accessibilityLabel).toBe("Hủy");
    expect(screen.getByPlaceholderText("Hủy").props.value).toBe("Cancel");
  });

  it("leaves what is marked translate=no alone, and what is inside it", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <Text translate="no">Cancel</Text>
        <View translate="no">
          <Text>Cancel</Text>
        </View>
      </I18nProvider>,
    );
    expect(screen.getAllByText("Cancel")).toHaveLength(2);
  });

  it("keeps what is in an element whose name comes and goes", async () => {
    const box = (name?: string) => (
      <I18nProvider initialLocale="vi">
        <View accessibilityLabel={name}>
          <TextInput testID="field" />
        </View>
      </I18nProvider>
    );
    const { rerender } = await render(box());
    const field = screen.getByTestId("field");
    for (const name of ["Cancel", undefined]) {
      await rerender(box(name));
      // As a truth value: a failure would print the whole element.
      expect(screen.getByTestId("field") === field).toBe(true);
    }
  });

  it("looks up strings and numbers that stand together as one sentence", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <Text>{3} of {7}</Text>
      </I18nProvider>,
    );
    expect(screen.getByText("3 / 7")).toBeTruthy();
  });

  it("fills a template of useT with the values the catalog has, and keeps the ones it lacks", async () => {
    await render(
      <I18nProvider initialLocale="vi">
        <Said words={["Cancel", "mom_20"]} />
      </I18nProvider>,
    );
    expect(screen.getByText("Mở Hủy trên mom_20")).toBeTruthy();
  });

  it("fills the same template in English as it is", async () => {
    await render(
      <I18nProvider initialLocale="en">
        <Said words={["Cancel", "mom_20"]} />
      </I18nProvider>,
    );
    expect(screen.getByText("Open Cancel on mom_20")).toBeTruthy();
  });
});

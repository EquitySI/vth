import { Text as NativeText, View } from "react-native";
import { AppShell, Icon, Screen, Skeleton } from "../../design/primitives";
import { InkContext, useColors } from "../../design/primitives/theme";
import { app, space, target } from "../../design/tokens/tokens";
import { appDestinations } from "./AppShellView";

// The shape of the app while the connection is checked (Spec 16 section 17.6, D-135): the tab bar on a phone, the side
// rail on a tablet, and the grouped parts of Home's lists, in place of a spinner. Nothing in it can be pressed; the
// words "Loading" are read out once.

const noop = () => undefined;

/** Menu's place in the bar and the rail: the button's look, with nothing behind it yet. */
function MenuPlace() {
  const colors = useColors();
  return (
    <View accessible={false} style={{ alignItems: "center", gap: 2, justifyContent: "center", minHeight: target.touch, minWidth: target.touch, paddingVertical: space[2] }}>
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="menu" size={24} />
      </InkContext.Provider>
      <NativeText style={{ color: colors.text.muted, fontSize: app.tabLabel, fontWeight: "500" }}>
        Menu
      </NativeText>
    </View>
  );
}

export function ShellShape() {
  return (
    <AppShell destinations={appDestinations(null)} active="home" onNavigate={noop} menu={<MenuPlace />}>
      <Screen title="Home" large>
        <Skeleton label="Loading the app" shape="grouped" rows={4} />
      </Screen>
    </AppShell>
  );
}

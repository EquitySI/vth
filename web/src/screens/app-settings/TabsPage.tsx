import { DEFAULT_TABS } from "../../design/contract/appPrefs";
import { Stack, Text, useDevice } from "../../design/primitives";
import { PlacesList, ResetOrder } from "../app-shell/MoreSheet";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// The order of the places: the same list as the More sheet, for who looks for it in Settings. The bar of a phone, and the
// rail of a tablet, are on the screen beside it and take the new order at once: they are the preview.

export function TabsPage({ onBack }: { onBack: () => void }) {
  const { prefs, change } = useAppPrefs();
  const phone = useDevice().widthClass === "phone";
  return (
    <SettingsPage title="Tabs" onBack={onBack}>
      <Text tone="muted">
        {phone ? "The bar at the bottom of the screen shows them in this order. It changes as you move them." : "The side rail shows them in this order. It changes as you move them."}
      </Text>
      <PlacesList order={prefs.tabs} phone={phone} onOrder={(tabs) => change({ tabs })} />
      <Stack direction="row" wrap>
        <ResetOrder order={prefs.tabs} onReset={() => change({ tabs: DEFAULT_TABS })} />
      </Stack>
    </SettingsPage>
  );
}

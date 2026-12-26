import { AppShell, Screen, Skeleton } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { splitPlaces, usePlaceName, type AppPlaceDef } from "./places";

// The shape of the app while the connection is checked (Spec 16 section 17.6): the places in the person's order, in the bar
// of a phone or the rail of a tablet, and the grouped rows of the Feed, in place of a spinner. Nothing in it can be
// pressed; the words "Loading" are read out once.

const noop = () => undefined;

export function ShellShape() {
  const { prefs } = useAppPrefs();
  const { bar, more } = splitPlaces(prefs.tabs);
  const nameOf = usePlaceName();
  const named = (places: AppPlaceDef[]) => places.map(({ id, icon }) => ({ id, icon, label: nameOf(id) }));
  return (
    <AppShell destinations={named(bar)} more={named(more)} active="feed" onNavigate={noop} onMore={noop} host={{ name: null, word: "Connecting", tone: "warning" }}>
      <Screen title={nameOf("feed")} large host>
        <Skeleton label="Loading the Feed" shape="grouped" rows={5} />
      </Screen>
    </AppShell>
  );
}

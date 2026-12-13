import { useState } from "react";
import { useOutlet } from "react-router-dom";
import { pluginsApi } from "../api/plugins";
import { Tabs, UpdatingMark } from "../design/primitives";
import { JsPluginsPanel } from "../plugins/JsPluginsPanel";
import { copyText } from "../screens/connections/copyText";
import { Plugins as PluginsScreen } from "../screens/plugins/Plugins";

const now = () => new Date().toISOString();

const TABS = [
  { id: "packages", label: "Python packages" },
  { id: "js", label: "JS plugins" },
] as const;

/** Plugins (S-27, Spec 16 section 18.26, Spec 37, Spec 41 section 8.5, `/plugins`): the tab Python packages shows what
 * `plugins list` reports and the commands a person copies into a terminal; the tab JS plugins shows the install command
 * and the installed JS plugins. The tab is in the address (`?tab=js`). Neither tab runs a change; every value from the
 * list is shown as text. */
export function Plugins() {
  // `/plugins/js/<name>` is a child route: one JS plugin in its own tab, in place of the two tabs.
  const outlet = useOutlet();
  const [active, setActive] = useState<"packages" | "js">(() => (new URLSearchParams(window.location.search).get("tab") === "js" ? "js" : "packages"));
  const select = (id: string) => {
    const next = id === "js" ? "js" : "packages";
    setActive(next);
    // Kept in the address, so a reload or a pasted link opens the same tab.
    window.history.replaceState(window.history.state, "", next === "js" ? "?tab=js" : window.location.pathname);
  };
  if (outlet) {
    return outlet;
  }
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <Tabs
        label="Plugin kinds"
        tabs={TABS}
        active={active}
        onSelect={select}
      >
        {active === "js" ? <JsPluginsPanel /> : <PluginsScreen api={pluginsApi} now={now} copy={copyText} />}
      </Tabs>
    </>
  );
}

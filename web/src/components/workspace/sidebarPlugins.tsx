import { installedTier, jsPluginAddress, type JsPluginItem } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { SidebarPlugins, isIconName } from "../../design/primitives";
import { usePluginsAvailable } from "../../plugins/available";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pluginOf } from "../../screens/workspace/places";

/** The installed JS plugins in the left bar, after Agents (Spec 41 section 8.5): one entry each under a "Plugins" label,
 *  by the title (`entryName`) and the icon of its manifest (a puzzle piece for an icon the app does not have), opening its own page,
 *  `/plugins/<owner>/<name>`. The Plugin manager itself is in the system menu. It is drawn on the PC only
 *  (`pluginsAvailable`). */
export function LeftBarPlugins(props: LeftBarPluginsProps) {
  // A phone and a tablet have no plugin entries, and read no plugin list.
  return usePluginsAvailable() ? <PluginEntries {...props} /> : null;
}

interface LeftBarPluginsProps {
  address: string;
  link: (to: string) => { href: string; onPress: () => void };
}

/** The title of an entry; the shown name when the title is empty or another installed plugin has the same one. */
function entryName(item: JsPluginItem, installed: readonly JsPluginItem[]): string {
  const title = item.title.trim();
  const alone = installed.every((other) => other.id === item.id || other.title.trim() !== title);
  return title !== "" && alone ? title : shownName(item.id, installedTier(item));
}

function PluginEntries({ address, link }: LeftBarPluginsProps) {
  const plugins = useJsPlugins();
  const installed = plugins.data ?? [];
  const open = pluginOf(address);
  return (
    <SidebarPlugins
      label="Plugins"
      items={installed
        .filter((item) => item.status === "ok")
        .map((item) => ({
          id: item.id,
          title: entryName(item, installed),
          icon: isIconName(item.icon) ? item.icon : "puzzle",
          current: open === item.id,
          ...link(jsPluginAddress(item.id)),
        }))}
    />
  );
}

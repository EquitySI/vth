import { jsPluginAddress } from "../../api/plugins";
import { SidebarPlugins, isIconName } from "../../design/primitives";
import { usePluginsAvailable } from "../../plugins/available";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pluginOf } from "../../screens/workspace/places";

/** The installed JS plugins in the left bar, after Agents (Spec 41 section 8.5): one entry each under a "Plugins" label,
 *  by the title and the icon of its manifest (a puzzle piece for an icon the app does not have), opening its own page,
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

function PluginEntries({ address, link }: LeftBarPluginsProps) {
  const plugins = useJsPlugins();
  const open = pluginOf(address);
  return (
    <SidebarPlugins
      label="Plugins"
      items={(plugins.data ?? [])
        .filter((item) => item.status === "ok")
        .map((item) => ({
          id: item.id,
          title: item.title || item.id,
          icon: isIconName(item.icon) ? item.icon : "puzzle",
          current: open === item.id,
          ...link(jsPluginAddress(item.id)),
        }))}
    />
  );
}

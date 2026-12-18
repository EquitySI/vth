import { jsPluginAddress } from "../../api/plugins";
import { SidebarLink } from "../../design/primitives";
import { usePluginsAvailable } from "../../plugins/available";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pluginOf } from "../../screens/workspace/places";

/** The installed JS plugins in the left bar, after Agents (Spec 41 section 8.5): one entry each, labelled by its id
 *  `<owner>/<name>` and opening its own page, `/plugins/<owner>/<name>`. The Plugins page itself is in the system menu.
 *  It is drawn on the PC only (`pluginsAvailable`). */
export function SidebarPlugins(props: SidebarPluginsProps) {
  // A phone and a tablet have no plugin entries, and read no plugin list.
  return usePluginsAvailable() ? <PluginEntries {...props} /> : null;
}

interface SidebarPluginsProps {
  address: string;
  link: (to: string) => { href: string; onPress: () => void };
}

function PluginEntries({ address, link }: SidebarPluginsProps) {
  const plugins = useJsPlugins();
  const open = pluginOf(address);
  return (
    <>
      {(plugins.data ?? [])
        .filter((item) => item.status === "ok")
        .map((item) => (
          <SidebarLink key={item.id} icon="puzzle" label={item.id} current={open === item.id ? "page" : false} {...link(jsPluginAddress(item.id))} />
        ))}
    </>
  );
}

import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate, useOutlet } from "react-router-dom";
import { pluginsApi } from "../api/plugins";
import { UpdatingMark } from "../design/primitives";
import { JsPluginsPanel } from "../plugins/JsPluginsPanel";
import { jsPluginKeys } from "../plugins/useJsPlugins";
import { copyText } from "../screens/connections/copyText";
import { readPluginsAddress } from "../screens/plugins/address";
import { Plugins as PluginsScreen } from "../screens/plugins/Plugins";

const now = () => new Date().toISOString();

/** Plugins (S-27, Spec 41 sections 15 to 17, `/plugins`): the community catalog with one-click changes for JS plugins.
 * The address is the view (`?tab=`, `?show=yanked`, `?change=`); a JS plugin's own tab is the child route
 * `/plugins/<owner>/<name>`. Phones and tablets never reach this page (COM-10): the router sends them Home. */
export function Plugins() {
  const outlet = useOutlet();
  const location = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  if (outlet) {
    return outlet;
  }
  return (
    <>
      {/* A read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <PluginsScreen
        api={pluginsApi}
        now={now}
        copy={copyText}
        address={readPluginsAddress(new URLSearchParams(location.search))}
        navigate={(to, options) => void navigate(to, options)}
        onChanged={() => void client.invalidateQueries({ queryKey: jsPluginKeys.list })}
        others={(listed) => <JsPluginsPanel exclude={listed} />}
      />
    </>
  );
}

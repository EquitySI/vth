import { pluginsApi } from "../api/plugins";
import { UpdatingMark } from "../design/primitives";
import { copyText } from "../screens/connections/copyText";
import { Plugins as PluginsScreen } from "../screens/plugins/Plugins";

const now = () => new Date().toISOString();

/** Plugins (S-27, Spec 16 section 18.26, Spec 37, `/plugins`): what `plugins list` reports and the commands a person
 * copies into a terminal. The page sends `plugins list` on load and on Refresh, and nothing else; it never runs a
 * change. Every value from the list is shown as text. */
export function Plugins() {
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <PluginsScreen api={pluginsApi} now={now} copy={copyText} />
    </>
  );
}

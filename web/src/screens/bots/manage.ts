import type { ReactNode } from "react";
import type { BotListItem } from "../../design/contract/bots";
import type { BotGroup } from "./bots";

/** What the PC's Bots page adds to the design's list: a menu on each bot row and on each department, and the New
 * department button. The menus and the dialogs they open are the page's (`components/bots/`), so the screen stays a
 * view of the list. */
export interface BotsManage {
  /** The menu at the end of a bot's row; null for the chief of staff, which cannot be deleted. */
  rowMenu: (bot: BotListItem) => ReactNode;
  /** The menu of a department's heading; null for the chief of staff and the bots with no department. */
  groupMenu: (group: BotGroup) => ReactNode;
  /** The header button that makes a department. */
  newDepartment: () => ReactNode;
  /** Opens the Delete dialog of a bot: the Agents table's row menu has Delete in its own menu. */
  askDelete: (bot: BotListItem) => void;
}

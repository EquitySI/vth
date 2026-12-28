import type { ReactNode } from "react";
import type { BotListItem } from "../../design/contract/bots";

/** A department of the list with its agents. */
export interface BotGroup {
  id: string;
  title: string;
  /** The department's head, or null. */
  head: string | null;
  items: BotListItem[];
}

/** What the page adds to the PC's list: Delete on each row, a menu on each department, and the New department
 * button. The menus and the dialogs they open are the page's (`components/bots/`), so the screen stays a
 * view of the list. */
export interface BotsManage {
  /** The menu of a department's heading; null for the chief of staff and the bots with no department. */
  groupMenu: (group: BotGroup) => ReactNode;
  /** The header button that makes a department. */
  newDepartment: () => ReactNode;
  /** Opens the Delete dialog of a bot: the Agents table's row menu has Delete in its own menu. */
  askDelete: (bot: BotListItem) => void;
}

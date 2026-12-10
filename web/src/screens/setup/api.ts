import { appSetConfig, appStatus, pickFile, pickFolder } from "../../api/desktop";
import { viewed } from "../../api/settings";
import type { SetupApi } from "../../design/contract/setup";

// The calls of Setup (S-32): the two commands of the desktop app itself (`app_status`, `app_set_config`) and its two
// system dialogs. There is no `vth` command here: this page says which program the app runs. A failed call rejects with
// the message the app gave, which the screen shows as it is.

export const setupApi: SetupApi = {
  status: () => viewed(() => appStatus()),
  // An empty field is `null`: the app then searches the PATH, or keeps its own folder. The answer is the status after the write.
  save: ({ cli, home }) =>
    viewed(async () => {
      await appSetConfig(cli.trim() || null, home.trim() || null);
      return appStatus();
    }),
  pickFile: () => viewed(() => pickFile()),
  pickFolder: () => viewed(() => pickFolder()),
};

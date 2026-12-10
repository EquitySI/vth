import type { QueryClient } from "@tanstack/react-query";
import type { BotsApi } from "../../design/contract/bots";

type Invalidating = Pick<QueryClient, "invalidateQueries">;

/** The sidebar, the dock and the other lists of bots (react-query, key `["bots"]`) read again after a bot was made or
 * changed here, so a new bot shows in the sidebar at once. */
export function botsChanged(queryClient: Invalidating): void {
  void queryClient.invalidateQueries({ queryKey: ["bots"] });
  void queryClient.invalidateQueries({ queryKey: ["shell"] });
}

/** The API with the other lists told after a write. */
export function appChanged(api: BotsApi, queryClient: Invalidating): BotsApi {
  return {
    ...api,
    create: async (input, signal) => {
      const bot = await api.create(input, signal);
      botsChanged(queryClient);
      return bot;
    },
    saveProfile: async (id, changes, signal) => {
      const result = await api.saveProfile(id, changes, signal);
      botsChanged(queryClient);
      return result;
    },
  };
}

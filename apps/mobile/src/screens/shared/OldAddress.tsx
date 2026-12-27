import { Redirect, useGlobalSearchParams, usePathname } from "expo-router";
import { landingOf } from "../app-shell/places";

/** An address no route has: a saved link of the app before still opens, and leads to the page the app has now, or to the Feed.
 * Its query goes along. */
export function OldAddress() {
  const path = usePathname();
  const { "not-found": _path, ...query } = useGlobalSearchParams<Record<string, string>>();
  const words = new URLSearchParams(query).toString();
  return <Redirect href={landingOf(words ? `${path}?${words}` : path) as never} />;
}

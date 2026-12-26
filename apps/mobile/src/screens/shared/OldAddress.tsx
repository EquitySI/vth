import { Redirect, useGlobalSearchParams, usePathname } from "expo-router";
import { appAddressOf } from "../app-shell/places";

/** A route of the app before: a saved link still opens it, and it leads to the page the app has now, or to the Feed. The key of
 * an account goes along. */
export function OldAddress() {
  const path = usePathname();
  const { account } = useGlobalSearchParams<{ account?: string }>();
  return <Redirect href={appAddressOf(account ? `${path}?account=${encodeURIComponent(account)}` : path) as never} />;
}

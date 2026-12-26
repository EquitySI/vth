import { Redirect } from "expo-router";

// The paired computer is in Settings.
export default function ComputersRoute() {
  return <Redirect href="/settings" />;
}

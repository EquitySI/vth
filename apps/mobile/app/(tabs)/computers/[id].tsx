import { Redirect } from "expo-router";

// The paired computer is in Settings.
export default function ComputerRoute() {
  return <Redirect href="/settings" />;
}

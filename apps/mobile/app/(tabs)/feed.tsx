import { Redirect } from "expo-router";

// The Feed is the root of the app; this address is the one other clients use for it.
export default function FeedAddressRoute() {
  return <Redirect href="/" />;
}

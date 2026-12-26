import { useLocalSearchParams } from "expo-router";
import { LiveScreen } from "../../src/screens/trading-live/LiveScreen";

// Live (S-43), with one account at `?account=<key>`.
export default function LiveRoute() {
  const { account } = useLocalSearchParams<{ account?: string }>();
  return <LiveScreen account={account || undefined} />;
}

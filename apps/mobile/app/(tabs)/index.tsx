import { useConnection } from "../../src/connection/provider";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Feed } from "../../src/screens/feed/Feed";

// The Feed: where the app starts. Another computer starts it afresh, so nothing of the one before is drawn.
export default function FeedRoute() {
  const { pairing } = useConnection();
  return <Feed key={pairing?.deviceId} onOpen={useOpenAddress()} />;
}

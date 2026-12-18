import type { MainLink } from "../../../design/contract/workers";
import { Notice } from "../../../design/primitives";
import { useNow } from "../../shared/clock";
import { linkBanner } from "../mainLink";

export interface MainLinkBannerProps {
  link: MainLink;
  onRetry: () => void;
}

/** The bar at the top of a workers page while its main does not answer; nothing while it answers. */
export function MainLinkBanner({ link, onRetry }: MainLinkBannerProps) {
  const now = useNow();
  const words = linkBanner(link, now);
  if (!words) {
    return null;
  }
  return (
    <Notice banner tone={words.tone} icon={words.icon} title={words.title} action={link.state === "offline" ? { label: "Try again", onPress: onRetry } : undefined}>
      {words.text}
    </Notice>
  );
}

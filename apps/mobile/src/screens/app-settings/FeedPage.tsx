import { DEFAULT_FEED_CARDS, type FeedCardId } from "../../design/contract/appPrefs";
import { FeedSketch, PreviewBox, ReorderList, Text, type IconName } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// Which cards the Feed shows and in which order (`/settings/feed`; "Choose cards" on the Feed opens it). A card that is off
// keeps its place, so it comes back where it was.

export const FEED_CARDS: Readonly<Record<FeedCardId, { label: string; icon: IconName }>> = {
  waiting: { label: "Waiting for you", icon: "clock" },
  alerts: { label: "Alerts", icon: "bell" },
  live: { label: "Live accounts", icon: "zap" },
  agents: { label: "Agents", icon: "bot" },
  chats: { label: "Active chats", icon: "message" },
  computers: { label: "Computers", icon: "laptop" },
};

export function FeedPage({ onBack }: { onBack: () => void }) {
  const { prefs, change, reset } = useAppPrefs();
  const cards = prefs.feedCards;
  const untouched = cards.every((card, at) => card.id === DEFAULT_FEED_CARDS[at]?.id && card.shown === DEFAULT_FEED_CARDS[at].shown);
  const order = (ids: string[]) => change({ feedCards: ids.flatMap((id) => cards.find((card) => card.id === id) ?? []) });
  return (
    <SettingsPage title="Feed cards" onBack={onBack} reset={{ label: "Reset the cards", off: untouched, onPress: () => reset("feedCards") }}>
      <Text tone="muted">Switch a card off to leave it out of the Feed. It keeps its place in the order.</Text>
      <ReorderList
        label="Feed cards"
        items={cards.map((card) => ({ id: card.id, label: FEED_CARDS[card.id].label, shown: card.shown }))}
        onOrder={order}
        onShown={(id, shown) => change({ feedCards: cards.map((card) => (card.id === id ? { ...card, shown } : card)) })}
      />
      <PreviewBox label="Preview">
        <FeedSketch cards={cards.filter((card) => card.shown).map((card) => ({ id: card.id, ...FEED_CARDS[card.id] }))} empty="Every card is off. The Feed only offers to choose cards." />
      </PreviewBox>
    </SettingsPage>
  );
}

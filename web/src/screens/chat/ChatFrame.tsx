import { useEffect, type ReactNode } from "react";
import { Icon, useDevice } from "../../design/primitives";
import css from "./ChatFrame.module.css";

// The frame of the Chat page (UX11-22): a one-line header (the agent's avatar and name, the badges, the actions), the
// session tabs in a row under it, and the body. A transcript scrolls itself (`bare`); anything else (a skeleton, a
// notice) sits in a centred column that scrolls. The composer is held at the bottom, so the page itself never scrolls.

export interface ChatFrameProps {
  /** The page's h1: who the conversation is with. */
  title: string;
  /** Before the title: the agent's avatar. */
  lead?: ReactNode;
  /** Under the title, where there are no tabs to show it: the chat's own title. */
  subtitle?: string | undefined;
  /** Scheduled, Agent off, the harness and model label: on a narrow header they take a line of their own. */
  badges?: ReactNode;
  actions?: ReactNode;
  /** A row under the header: the session tabs. */
  tabs?: ReactNode;
  /** Stays under the header while the transcript scrolls. */
  banner?: ReactNode;
  children: ReactNode;
  /** The children scroll by themselves (a `Transcript`): no scroller is drawn around them. */
  bare?: boolean | undefined;
  footer?: ReactNode;
  /** A phone's way back to the list of chats. */
  back?: { label: string; onPress: () => void } | undefined;
  /** Inside a page of its own (the Sessions tab of an agent): a region with an h2, and the page keeps its title. */
  embedded?: boolean | undefined;
}

export function ChatFrame({ title, lead, subtitle, badges, actions, tabs, banner, children, bare = false, footer, back, embedded = false }: ChatFrameProps) {
  const { platform } = useDevice();
  useEffect(() => {
    if (!embedded) {
      document.title = "Chat - Vector Trading";
    }
  }, [embedded]);
  const Name = embedded ? "h2" : "h1";
  const Frame = embedded ? "section" : "main";
  const name = (
    <Name className={css.name} dir="auto">
      {title}
    </Name>
  );
  return (
    <Frame className={css.page} data-platform={platform} {...(embedded ? { "data-embedded": "", "aria-label": "Chat" } : {})}>
      <header className={css.bar}>
        {back ? (
          <button type="button" className={css.back} aria-label={back.label} onClick={back.onPress}>
            <Icon name="chevronLeft" size={22} />
          </button>
        ) : null}
        {lead ? <span className={css.lead}>{lead}</span> : null}
        {subtitle ? (
          <div className={css.titles}>
            {name}
            <span className={css.subtitle} dir="auto">
              {subtitle}
            </span>
          </div>
        ) : (
          name
        )}
        {badges ? <div className={css.badges}>{badges}</div> : null}
        {actions ? <div className={css.actions}>{actions}</div> : null}
      </header>
      {tabs ? <div className={css.tabsRow}>{tabs}</div> : null}
      {banner ? <div className={css.banner}>{banner}</div> : null}
      {bare ? (
        children
      ) : (
        <div className={css.scroll}>
          <div className={css.column}>{children}</div>
        </div>
      )}
      {footer ? (
        <div className={css.foot}>
          <div className={css.footColumn}>{footer}</div>
        </div>
      ) : null}
    </Frame>
  );
}

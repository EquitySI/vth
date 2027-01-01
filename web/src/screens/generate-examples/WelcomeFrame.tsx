import { useEffect, type ReactNode } from "react";
import { Icon } from "../../design/primitives";
import { useT } from "../../i18n";
import css from "./welcomeFrame.module.css";

// The layout of the first-run page (the design's, FINAL-77): one centred column with the product, the title and the lead
// above the page's own parts. It stands alone, so it is the window's main landmark and gives the document its title.

export interface WelcomeFrameProps {
  title: string;
  lead: string;
  children: ReactNode;
}

export function WelcomeFrame({ title, lead, children }: WelcomeFrameProps) {
  const t = useT();
  useEffect(() => {
    document.title = `${t(title)} - Vector Trading`;
  }, [title, t]);
  return (
    <main className={css.page}>
      <div className={css.column}>
        <header className={css.header}>
          <span className={css.brand}>
            <span className={css.mark} aria-hidden="true">
              <Icon name="chart" size={16} />
            </span>
            <span className={css.product}>Vector Trading</span>
          </span>
          <h1 className={css.title}>{title}</h1>
          <p className={css.lead}>{lead}</p>
        </header>
        <div className={css.body}>{children}</div>
      </div>
    </main>
  );
}

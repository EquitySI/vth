import { EmptyState, Screen } from "../../design/primitives";
import { NavLink } from "../../design/primitives/navlink";

// What an address no screen answers, and a screen that threw, look like: the app's own empty-state look, a short line
// and the way home. Neither shows the error, its message or its stack.

export interface NotFoundViewProps {
  /** `missing`: no route matches the address. `error`: a route threw while it drew. */
  kind: "missing" | "error";
  /** The page title: the one h1 and the document title. */
  title: string;
  /** The one line under the icon, then the hint. */
  line: string;
  text: string;
  /** The label of the link home. */
  homeLabel: string;
  href: string;
  onHome: () => void;
}

export function NotFoundView({ kind, title, line, text, homeLabel, href, onHome }: NotFoundViewProps) {
  return (
    <Screen title={title}>
      <EmptyState icon={kind === "missing" ? "search" : "alert"} title={line}>
        <p>{text}</p>
        <p>
          <NavLink className="text-accent underline" href={href} onPress={onHome}>
            {homeLabel}
          </NavLink>
        </p>
      </EmptyState>
    </Screen>
  );
}

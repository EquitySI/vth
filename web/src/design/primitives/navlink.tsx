import type { MouseEvent, ReactNode } from "react";

// A link that moves inside the app: it carries its address, so it can be copied or opened in a new
// window, and a plain press only changes the address of this one.

export interface NavTarget {
  href: string;
  onPress: () => void;
}

export function NavLink(props: NavTarget & {
  className?: string | undefined;
  /** "page": this address; "true": the place the open address belongs to. */
  current?: boolean | "page" | "true" | undefined;
  label?: string | undefined;
  title?: string | undefined;
  /** Marks the links of one list, so its arrow keys can find them. */
  "data-agent"?: string | undefined;
  /** An entry of the left bar: the arrow keys move between all of them (see `Sidebar`). */
  entry?: boolean | undefined;
  tabIndex?: number | undefined;
  /** A press is on its way: the link says so and `onPress` runs through the caller, which ignores a second press. */
  busy?: boolean | undefined;
  onFocus?: (() => void) | undefined;
  children: ReactNode;
}) {
  const press = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    props.onPress();
  };
  return (
    <a
      className={props.className}
      href={props.href}
      aria-current={props.current === true ? "page" : props.current || undefined}
      aria-label={props.label}
      aria-busy={props.busy || undefined}
      title={props.title}
      data-agent={props["data-agent"]}
      data-entry={props.entry || undefined}
      tabIndex={props.tabIndex}
      onFocus={props.onFocus}
      onClick={press}
    >
      {props.children}
    </a>
  );
}

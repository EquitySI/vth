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
      title={props.title}
      onClick={press}
    >
      {props.children}
    </a>
  );
}

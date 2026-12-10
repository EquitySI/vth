import { createContext, useContext } from "react";

// Where a grouped list or a placeholder is drawn decides how it is padded: inside a Card of the app (which already
// pads its body) rows run edge to edge; inside a GroupCard the placeholder takes the card's own surface.

/** A Card of the app holds this: its body is padded, so a list inside it is not rounded or inset again. */
export const InCardContext = createContext(false);

/** A GroupCard holds this: its surface is the card's. */
export const InGroupCardContext = createContext(false);

export function useInCard(): boolean {
  return useContext(InCardContext);
}

export function useInGroupCard(): boolean {
  return useContext(InGroupCardContext);
}

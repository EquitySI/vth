import { Dimensions } from "react-native";

/** The window's width in points, as `useWindowDimensions` reads it. */
export function setWidth(width: number, height = 900): void {
  Dimensions.set({ window: { width, height, scale: 2, fontScale: 1 }, screen: { width, height, scale: 2, fontScale: 1 } });
}

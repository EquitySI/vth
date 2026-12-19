import css from "./icons.module.css";

// A small set of line icons, 24 x 24, drawn with strokes so they take the text color. An icon
// never stands alone: a label, a title or an aria-label names what it does.

const paths = {
  overview: "M4 11.5 12 4l8 7.5M6 10v9h12v-9M10 19v-5h4v5",
  flask: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4A2 2 0 0 0 19 18l-5-9V3M8 14h8",
  runs: "M4 6h16M4 12h16M4 18h10",
  optimize: "M4 20V10m6 10V4m6 16v-7m4 7H3",
  database: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3Zm0 0v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6",
  layers: "m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5m-18 4 9 5 9-5",
  sliders: "M5 5v6m0 4v4M12 5v2m0 4v8M19 5v8m0 4v2M3 11h4m3-4h4m3 6h4",
  paper: "M7 3h8l4 4v14H7V3Zm8 0v4h4M10 12h6m-6 4h6",
  plug: "M9 3v5m6-5v5M7 8h10v3a5 5 0 0 1-10 0V8Zm5 8v5",
  bot: "M12 3v3M6 9h12a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2Zm-4 4v2m20-2v2M9 13v1m6-1v1",
  calendar: "M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Zm0 5h14M8 3v4m8-4v4",
  message: "M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H10l-5 4v-4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z",
  puzzle: "M10 4a2 2 0 1 1 4 0v2h4v4h-2a2 2 0 1 0 0 4h2v4H6v-3a2 2 0 1 0-4 0v-1h4V6h4V4Z",
  key: "M14 10a4 4 0 1 1-1.2-2.8L21 15v3h-3v-2h-2v-2h-2l-1.8-1.8",
  phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm3 15h2",
  settings:
    "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Zm0-6 1.2 2.4 2.6-.7 1 2.5 2.6.8-.4 2.7L21 12l-1.99 1.3.4 2.7-2.6.8-1 2.5-2.6-.7L12 21l-1.2-2.4-2.6.7-1-2.5-2.6-.8.4-2.7L3 12l1.99-1.3-.4-2.7 2.6-.8 1-2.5 2.6.7L12 3Z",
  book: "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3V4Zm0 13a3 3 0 0 1 3-3h11",
  search: "m20 20-4.2-4.2M10.5 17a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13Z",
  close: "m6 6 12 12M18 6 6 18",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  chevronRight: "m9 6 6 6-6 6",
  chevronLeft: "m15 6-6 6 6 6",
  chevronDown: "m6 9 6 6 6-6",
  chevronUp: "m6 15 6-6 6 6",
  check: "m5 12.5 4.5 4.5L19 7.5",
  alert: "M12 4 2.5 20h19L12 4Zm0 6v4m0 3v.5",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-10v6m0-9v.5",
  wifi: "M3 9a14 14 0 0 1 18 0M6 12.5a10 10 0 0 1 12 0M9 16a5 5 0 0 1 6 0m-3 3.5v.5",
  wifiOff: "M3 3l18 18M3 9a14 14 0 0 1 4-2.4M10 5.1A14 14 0 0 1 21 9M6 12.5a10 10 0 0 1 3-1.9M13.4 10.1a10 10 0 0 1 4.6 2.4M9 16a5 5 0 0 1 6 0m-3 3.5v.5",
  pause: "M8 5v14m8-14v14",
  play: "M7 4.5v15l12-7.5-12-7.5Z",
  stop: "M6 6h12v12H6Z",
  refresh: "M20 11a8 8 0 0 0-14.5-4.5L4 8m0-4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16m0 4v-4h-4",
  copy: "M9 9h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1Zm-4 6H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1",
  trash: "M4 7h16M9 7V4h6v3m-8 0 1 13h8l1-13M10 11v6m4-6v6",
  external: "M14 4h6v6m0-6-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  shield: "M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6l-7-3Zm-3 9 2.2 2.2L15 10",
  lock: "M7 11h10a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1Zm2 0V8a3 3 0 1 1 6 0v3",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-14v5l3 2",
  sparkles: "M9 4l1.6 4.4L15 10l-4.4 1.6L9 16l-1.6-4.4L3 10l4.4-1.6L9 4Zm9 9 .9 2.1L21 16l-2.1.9L18 19l-.9-2.1L15 16l2.1-.9L18 13Z",
  send: "M4 12 20 4l-5 16-3.5-6.5L4 12Zm7.5 1.5L20 4",
  sun: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm0-13v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4",
  moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z",
  monitor: "M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm5 15h6m-3-3v3",
  laptop: "M5 6a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v9H5V6Zm-3 9h20v1a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-1Z",
  panelRight: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm11 0v14",
  panelBottom: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm-1 9h18",
  splitRight: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm8 0v14",
  terminal: "m5 8 4 4-4 4m7 0h7",
  zap: "M13 3 5 13.5h6L10 21l9-11.5h-6L13 3Z",
  halt: "M8 3h8l5 5v8l-5 5H8l-5-5V8l5-5Zm-.5 9h9",
  pin: "M9 4h6l-1 6 3 3H7l3-3-1-6Zm3 9v8",
  menu: "M4 7h16M4 12h16M4 17h16",
  filter: "M4 5h16l-6 8v6l-4-2v-4L4 5Z",
  download: "M12 4v11m0 0-4-4m4 4 4-4M5 20h14",
  upload: "M12 16V5m0 0-4 4m4-4 4 4M5 20h14",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  tag: "M4 4h7l9 9-7 7-9-9V4Zm3.5 3.5v.5",
  book2: "M6 4h12v16H6V4Zm3 4h6m-6 4h6",
  chart: "M4 20V4m0 16h16M8 15l3-4 3 2 5-7",
  wallet: "M4 7h15a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7Zm0 0V5a1 1 0 0 1 1-1h11M16 14h2",
  home: "M4 11.5 12 4l8 7.5M6 10v9h12v-9",
  grid: "M4 4h6v6H4V4Zm10 0h6v6h-6V4ZM4 14h6v6H4v-6Zm10 0h6v6h-6v-6Z",
  dot: "M12 12.01v-.02",
  arrowRight: "M5 12h14m-5-5 5 5-5 5",
  arrowUp: "M12 19V5m-5 5 5-5 5 5",
  arrowDown: "M12 5v14m-5-5 5 5 5-5",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9c0-3.9 3.1-7 7-7s7 3.1 7 7",
  file: "M7 3h8l4 4v14H7V3Zm8 0v4h4",
  upload2: "M4 17v3h16v-3M12 4v11",
  merge: "M7 4v6a5 5 0 0 0 5 5h5m0 0-3-3m3 3-3 3M7 4v16",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-9-9h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  server: "M5 4h14a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm0 9h14a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1Zm3-6.5v.5m0 8v.5",
  eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Zm9.5 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
  eyeOff: "M3 3l18 18M10.6 6a9.6 9.6 0 0 1 1.4-.1c6 0 9.5 6.1 9.5 6.1a16 16 0 0 1-2.7 3.4M6.5 7.4A16 16 0 0 0 2.5 12S6 18.1 12 18.1a9 9 0 0 0 3.6-.8M9.9 9.9a3 3 0 0 0 4.2 4.2",
  circle: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  skip: "M4 5v14l9-7-9-7Zm12 0v14",
  edit: "M4 20h4L19 9l-4-4L4 16v4Zm9.5-13.5 4 4",
  bell: "M12 3v2m6 11v-5a6 6 0 0 0-12 0v5l-2 3h16l-2-3ZM10 21a2 2 0 0 0 4 0",
  maximize: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  minimize: "M9 4v5H4m16 0h-5V4M4 15h5v5m11-5h-5v5",
  panelLeft: "M5 4h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm4 0v16",
  image: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Zm-1 12 5.5-5.5 4 4 3-3L21 17M9 9.5v.01",
  more: "M5 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2Zm7 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2Zm7 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z",
} as const;

export type IconName = keyof typeof paths;

/** Whether a name is one of this set: a manifest names its icon in a string. */
export function isIconName(name: string): name is IconName {
  return Object.hasOwn(paths, name);
}

export interface IconProps {
  name: IconName;
  /** Pixel size; default 18. */
  size?: 14 | 16 | 18 | 20 | 22 | 24 | 32 | undefined;
}

/** A decorative icon: hidden from screen readers; the control or text beside it names the action. */
export function Icon({ name, size = 18 }: IconProps) {
  return (
    <svg
      className={css.icon}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={paths[name]} />
    </svg>
  );
}

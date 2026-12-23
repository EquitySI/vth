// Rewrites vtpair:// links to /pair?link=<encoded>; a start with no link goes to / (Spec 30 Section 6.2 & 6.10.1)

export function redirectSystemPath({
  path,
  initial: _initial,
}: {
  path: string;
  initial: boolean;
}) {
  const trimmed = path.trim();
  const normalized =
    trimmed.startsWith("/") && trimmed.toLowerCase().startsWith("/vtpair://")
      ? trimmed.slice(1)
      : trimmed;

  // The router hands over the root of the app's scheme when no link opened the app.
  if (/^vtpair:\/{2,}$/i.test(normalized)) return "/";

  if (normalized.toLowerCase().startsWith("vtpair://")) {
    return `/pair?link=${encodeURIComponent(normalized)}`;
  }
  return path;
}

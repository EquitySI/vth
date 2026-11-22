// Rewrites vtpair:// URLs to /pair?link=<encoded> (Spec 30 Section 6.2 & 6.10.1; Issue #51)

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

  if (normalized.toLowerCase().startsWith("vtpair://")) {
    return `/pair?link=${encodeURIComponent(normalized)}`;
  }
  return path;
}

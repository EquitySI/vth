// Rewrites vtpair:// URLs to /pair?link=<encoded> (Spec 30 Section 6.2 & 6.10.1; stub for #51)

export function redirectSystemPath({
  path,
  initial: _initial,
}: {
  path: string;
  initial: boolean;
}) {
  if (path.startsWith("vtpair://")) {
    return `/pair?link=${encodeURIComponent(path)}`;
  }
  return path;
}

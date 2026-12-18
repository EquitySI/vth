/** The addresses of the app the research screens link to, as this app has them: the design names the Alpha library's open
 * alpha `alpha`, and the library reads `open`. */
export function appAddress(address: string): string {
  const alpha = /^\/research\/alphas\?alpha=(.*)$/.exec(address);
  return alpha ? `/research/alphas?open=${alpha[1] ?? ""}` : address;
}

/** The query of an address: `/research/runs?alpha=mom_demo&page=2` gives `alpha=mom_demo&page=2`. */
export function queryOf(address: string): URLSearchParams {
  const at = address.indexOf("?");
  return new URLSearchParams(at === -1 ? "" : address.slice(at + 1));
}

export function pathOf(address: string): string {
  const at = address.indexOf("?");
  return at === -1 ? address : address.slice(0, at);
}

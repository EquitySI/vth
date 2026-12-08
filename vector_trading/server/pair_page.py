"""The static ``GET /pair`` page of remote mode (Spec 30 section 12.6).

One HTML document with no secret: the server's advertised address and name, and a button that
opens the app. No script, no form, no external resource, no pairing code. Everything on it comes
from the server's own configuration, never from the request.
"""

from __future__ import annotations

import html

from vector_trading.services.remote.link import build_link

__all__ = ["PAIR_PAGE_HEADERS", "render_pair_page"]

PAIR_PAGE_HEADERS: tuple[tuple[str, str], ...] = (
    ("content-type", "text/html; charset=utf-8"),
    ("cache-control", "no-store"),
    (
        "content-security-policy",
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    ),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "no-referrer"),
)

_STYLE = """
:root { color-scheme: light dark; }
body {
  font-family: system-ui, sans-serif;
  line-height: 1.5;
  max-width: 28rem;
  margin: 0 auto;
  padding: 1.5rem 1rem;
}
h1 { font-size: 1.4rem; overflow-wrap: anywhere; }
a.open {
  display: block;
  text-align: center;
  padding: 0.9rem;
  margin: 1.5rem 0;
  border-radius: 0.5rem;
  background: #2563eb;
  color: #fff;
  font-weight: 600;
  text-decoration: none;
}
code { font-size: 1.1rem; overflow-wrap: anywhere; }
"""


def render_pair_page(name: str, host: str, port: int, fp: str | None) -> bytes:
    """Build the page for the advertised ``host:port``; ``fp`` is set for a TLS server."""
    title = html.escape(f"Pair a phone with {name}")
    app_link = html.escape(build_link(host, port, name, fp=fp))
    clean = host.removeprefix("[").removesuffix("]")
    shown = f"[{clean}]" if ":" in clean else clean
    # A typed address is plain HTTP, so a TLS server offers only the button, whose link carries
    # the certificate fingerprint.
    typed = ""
    if fp is None:
        typed = (
            "<p>Or, in the app, tap Pair with a PC and type: "
            f"<code>{html.escape(f'{shown}:{port}')}</code></p>\n"
        )

    page = (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n"
        f"<style>{_STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>{title}</h1>\n"
        "<p>Open the app on this phone. You will type the code shown on the PC.</p>\n"
        f'<a class="open" href="{app_link}">Open the app</a>\n'
        f"{typed}"
        "<p>No app yet? Install the Vector Trading Harness app, then open this page again.</p>\n"
        "</body>\n"
        "</html>\n"
    )
    return page.encode("utf-8")

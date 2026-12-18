"""The sign-in page a laptop browser gets from ``vth serve --remote`` before it is paired.

Every path of the web UI needs the operator token in remote mode, the files of the UI too, so a
browser that holds no token gets this one page instead: a form that sends the pairing code made at
the main's console (``vth remote pair --scope operator``, or Pair a laptop on the Devices screen)
to ``POST /pair/laptop``. No script, no external resource and nothing taken from the request
except the error line the server chose. The server name comes from its own configuration.
"""

# TODO(design-port: UX-10): the design of the laptop pairing screen is not ready; this page is
# built plainly and keeps the server-side form when the design is ported.

from __future__ import annotations

import html

__all__ = ["LAPTOP_PAGE_HEADERS", "LAPTOP_PAIR_PATH", "render_laptop_page"]

#: Where the form sends the code: a path outside ``/api/``, answered by the auth middleware.
LAPTOP_PAIR_PATH = "/pair/laptop"

LAPTOP_PAGE_HEADERS: tuple[tuple[str, str], ...] = (
    ("content-type", "text/html; charset=utf-8"),
    ("cache-control", "no-store"),
    (
        "content-security-policy",
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'",
    ),
    ("x-frame-options", "DENY"),
    # Not no-referrer: under it a browser sends ``Origin: null`` with the form, which the origin
    # guard refuses. same-origin sends no referrer to another site and this server's own origin.
    ("referrer-policy", "same-origin"),
)

_STYLE = """
:root { color-scheme: light dark; }
body {
  font-family: system-ui, sans-serif;
  line-height: 1.5;
  max-width: 26rem;
  margin: 0 auto;
  padding: 2rem 1rem;
}
h1 { font-size: 1.4rem; overflow-wrap: anywhere; }
label { display: block; margin-top: 1rem; font-weight: 600; }
input {
  display: block;
  box-sizing: border-box;
  width: 100%;
  padding: 0.6rem;
  margin-top: 0.3rem;
  font-size: 1.1rem;
}
button {
  margin-top: 1.5rem;
  width: 100%;
  padding: 0.8rem;
  border: 0;
  border-radius: 0.5rem;
  background: #2563eb;
  color: #fff;
  font-weight: 600;
  font-size: 1rem;
}
p.error { color: #b91c1c; font-weight: 600; }
code { overflow-wrap: anywhere; }
"""


def render_laptop_page(name: str, error: str | None = None) -> bytes:
    """Build the page for the server called ``name``; ``error`` is a line the server wrote."""
    title = html.escape(f"Pair this browser with {name}")
    problem = f'<p class="error" role="alert">{html.escape(error)}</p>\n' if error else ""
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
        "<main>\n"
        f"<h1>{title}</h1>\n"
        "<p>This browser is not paired. On the main computer, open Devices and choose "
        "Pair a laptop, or run <code>vth remote pair --scope operator</code>, "
        "then type the code here.</p>\n"
        f"{problem}"
        f'<form method="post" action="{LAPTOP_PAIR_PATH}">\n'
        '<label for="code">Pairing code</label>\n'
        '<input id="code" name="code" required autocomplete="one-time-code" '
        'autocapitalize="characters" spellcheck="false" maxlength="32" placeholder="ABCD-EFGH">\n'
        '<label for="device_name">Name of this laptop</label>\n'
        '<input id="device_name" name="device_name" required maxlength="64" value="Laptop">\n'
        '<button type="submit">Pair</button>\n'
        "</form>\n"
        "<p>A paired laptop can run backtests, optimizations, data downloads, paper trading "
        "and schedules. It cannot run live trading, see account keys or manage devices.</p>\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )
    return page.encode("utf-8")

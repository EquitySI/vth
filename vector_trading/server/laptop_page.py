"""The pairing page a laptop browser gets from ``vth serve --remote`` before it is paired.

Every path of the web UI needs the operator token in remote mode, the files of the UI too, so a
browser that holds no token gets this one page instead (UX11-30). It has three steps:

1. Compare the fingerprint: the main's name, address, version and the SHA-256 fingerprint of the
   certificate it serves, in the colon groups the main's Devices page shows, with "They differ"
   and "They match". Both are links to a part of this page (``#differ``, ``#match``) that CSS
   ``:target`` shows: choosing either sends no request, and the "They differ" part holds no form,
   so nothing is sent when they differ.
2. Type the code: the form that sends the code made at the main (``vth remote pair --scope
   operator``, or Pair a laptop on the Devices screen) to ``POST /pair/laptop``. A refusal says
   why; while the main takes no code (``retry_after``), Pair is off and the page loads itself again
   when the wait is over.
3. The paired page, with the way into the main.

No script, no external resource and nothing taken from the request except a laptop name that
passed the server's check. The rest comes from the server's own configuration.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "DEFAULT_NAME",
    "LAPTOP_PAGE_HEADERS",
    "LAPTOP_PAIR_PATH",
    "MainFacts",
    "PageNotice",
    "fingerprint_groups",
    "render_laptop_page",
    "render_paired_page",
]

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

#: What the scope ``operator`` may and may never do (the main's Devices page says the same).
MAY = (
    "Run backtests and optimizations",
    "Download data that needs no broker login",
    "Start and stop paper trading",
    "Make and change schedules",
    "Halt an account (connectors halt)",
)
NEVER = (
    "Run live trading",
    "See or change accounts and keys",
    "Pair, revoke or manage devices and workers",
)

DEFAULT_NAME = "Laptop"

_STYLE = """
:root {
  color-scheme: light dark;
  --line: #d4d4d8;
  --muted: #52525b;
  --accent: #2563eb;
  --ok: #15803d;
  --warn: #b45309;
  --danger: #b91c1c;
  --soft: #f4f4f5;
}
@media (prefers-color-scheme: dark) {
  :root {
    --line: #3f3f46;
    --muted: #a1a1aa;
    --accent: #3b82f6;
    --ok: #4ade80;
    --warn: #fbbf24;
    --danger: #f87171;
    --soft: #27272a;
  }
}
body {
  font-family: system-ui, sans-serif;
  line-height: 1.5;
  max-width: 64rem;
  margin: 0 auto;
  padding: 2rem 1rem;
  background: Canvas;
  color: CanvasText;
}
h1 { font-size: 1.5rem; margin: 0 0 0.25rem; overflow-wrap: anywhere; }
h2 { font-size: 1.05rem; margin: 0 0 0.75rem; }
p { margin: 0.5rem 0; }
h2.flat { margin: 0; }
.sub, .muted { color: var(--muted); }
.cols { display: grid; gap: 1rem; margin-top: 1.5rem; }
@media (min-width: 52rem) { .cols { grid-template-columns: 3fr 2fr; align-items: start; } }
.card {
  border: 1px solid var(--line);
  border-radius: 0.75rem;
  padding: 1.25rem;
  margin-bottom: 1rem;
}
.card.ok { border-color: var(--ok); }
.notice {
  border-left: 4px solid var(--warn);
  background: var(--soft);
  padding: 0.75rem 1rem;
  border-radius: 0.5rem;
  margin: 0.75rem 0;
}
.notice.danger { border-left-color: var(--danger); }
.notice strong { display: block; }
.badge {
  display: inline-block;
  border: 1px solid currentColor;
  border-radius: 999px;
  padding: 0 0.6rem;
  font-size: 0.85rem;
  font-weight: 600;
}
.badge.ok { color: var(--ok); }
.badge.info { color: var(--accent); }
.row { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin-top: 0.75rem; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1rem; margin: 0.75rem 0; }
dt { color: var(--muted); }
dd { margin: 0; font-family: ui-monospace, monospace; overflow-wrap: anywhere; }
figure.fp { margin: 0.75rem 0; padding: 0.75rem; background: var(--soft); border-radius: 0.5rem; }
figure.fp figcaption { font-size: 0.9rem; color: var(--muted); margin-bottom: 0.5rem; }
figure.fp.struck .groups { text-decoration: line-through; opacity: 0.55; }
.groups { font-family: ui-monospace, monospace; font-size: 1.15rem; direction: ltr; }
.groups div { display: flex; gap: 0.75rem; }
.groups .n { color: var(--muted); min-width: 1.5rem; text-align: right; }
.whole {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
label { display: block; margin-top: 1rem; font-weight: 600; }
.hint { font-size: 0.9rem; color: var(--muted); }
input {
  display: block;
  box-sizing: border-box;
  width: 100%;
  max-width: 24rem;
  padding: 0.6rem;
  margin-top: 0.3rem;
  font-size: 1.1rem;
}
input#code { font-family: ui-monospace, monospace; letter-spacing: 0.1em; }
a.button, button {
  display: inline-block;
  box-sizing: border-box;
  padding: 0.65rem 1.1rem;
  border: 1px solid var(--accent);
  border-radius: 0.5rem;
  background: var(--accent);
  color: #fff;
  font: inherit;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
}
a.button.danger { background: transparent; color: var(--danger); border-color: var(--danger); }
a.button.ghost { background: transparent; color: var(--accent); }
button:disabled { opacity: 0.5; cursor: not-allowed; }
.off { color: var(--warn); font-variant-numeric: tabular-nums; }
ul { margin: 0.25rem 0 0.75rem; padding-left: 1.25rem; }
code { overflow-wrap: anywhere; }
"""

# The step the page opens on is last; the other two show only while targeted, and hide it then.
_STEP_STYLE = """
#{a}, #{b} {{ display: none; }}
#{a}:target, #{b}:target {{ display: block; }}
#{a}:target ~ #{first}, #{b}:target ~ #{first} {{ display: none; }}
"""


@dataclass(frozen=True)
class MainFacts:
    """What the page says of the main, from the server's own configuration."""

    name: str
    version: str
    #: The address a laptop opens: ``https://100.101.102.103:8765``.
    address: str
    #: In words: "VPN, encrypted (TLS)".
    network: str
    #: The SHA-256 fingerprint (hex) of the certificate this server serves; None on plain HTTP.
    fingerprint: str | None


@dataclass(frozen=True)
class PageNotice:
    """A line the server chose: what happened, and which side acts."""

    title: str
    body: str
    tone: Literal["warning", "danger"] = "warning"


def fingerprint_groups(fingerprint: str) -> list[str]:
    """``4f3a91…`` as the main's Devices page shows it: upper-case pairs, ``["4F", "3A", …]``."""
    plain = fingerprint.replace(":", "").strip().upper()
    return [plain[at : at + 2] for at in range(0, len(plain), 2)]


def _e(text: str) -> str:
    return html.escape(text)


def _notice(notice: PageNotice, alert: bool = True) -> str:
    tone = " danger" if notice.tone == "danger" else ""
    role = ' role="alert"' if alert else ""
    return (
        f'<div class="notice{tone}"{role}><strong>{_e(notice.title)}</strong>'
        f"{_e(notice.body)}</div>\n"
    )


def _fingerprint(label: str, fingerprint: str, struck: bool = False) -> str:
    groups = fingerprint_groups(fingerprint)
    rows = []
    for at in range(0, len(groups), 4):
        cells = "".join(f"<span>{group}</span>" for group in groups[at : at + 4])
        rows.append(f'<div><span class="n">{at // 4 + 1}</span>{cells}</div>')
    struck_class = " struck" if struck else ""
    return (
        f'<figure class="fp{struck_class}"><figcaption>{_e(label)}</figcaption>'
        f'<span class="whole" translate="no">{":".join(groups)}</span>'
        f'<div class="groups" translate="no" aria-hidden="true">{"".join(rows)}</div>'
        "</figure>\n"
    )


def _compare(main: MainFacts) -> str:
    name = _e(main.name)
    if main.fingerprint:
        shown = _fingerprint(
            f"Fingerprint of the certificate served at {main.address}", main.fingerprint
        )
        shown += (
            '<p class="hint">For the strongest check, open the certificate from the padlock in '
            "this browser's address bar: its SHA-256 fingerprint must be the same too.</p>\n"
        )
    else:
        shown = _notice(
            PageNotice(
                "No fingerprint to compare",
                "This address is plain HTTP, so nothing proves which machine answers. "
                "Use the main's VPN address.",
            ),
            alert=False,
        )
    facts = "".join(
        f"<dt>{label}</dt><dd>{_e(value)}</dd>"
        for label, value in (
            ("Main", main.name),
            ("Address", main.address),
            ("Network", main.network),
            ("Version", main.version),
        )
    )
    return (
        '<section class="card" aria-labelledby="compare-title">\n'
        '<h2 id="compare-title">1. Compare the fingerprint</h2>\n'
        f"<p>On {name} itself, open Devices and press Pair a new device, Laptop. It shows its "
        "certificate's fingerprint. Compare it, row by row, with the one below. Go on only if "
        "every group is the same.</p>\n"
        f"{shown}<dl>{facts}</dl>\n"
        '<div class="row"><a class="button danger" href="#differ">They differ</a>'
        '<a class="button" href="#match">They match</a></div>\n'
        "</section>\n"
        '<section class="card" aria-labelledby="code-first-title">\n'
        '<h2 id="code-first-title">2. Type the code</h2>\n'
        '<p class="muted">Compare the fingerprint first: the code is typed only into a main you '
        "have checked.</p>\n"
        "</section>\n"
    )


def _differ(main: MainFacts) -> str:
    name = _e(main.name)
    struck = ""
    if main.fingerprint:
        struck = _fingerprint(
            "The fingerprint served here (do not trust it)", main.fingerprint, True
        )
    return (
        '<section class="card" aria-labelledby="differ-title">\n'
        '<h2 id="differ-title">1. Compare the fingerprint</h2>\n'
        '<div class="notice danger"><strong>Stop: do not pair</strong>'
        f"The fingerprint served at {_e(main.address)} is not the one at {name}'s "
        "own console. Something else may be answering at this address. Nothing was sent and no "
        f"token was kept. Close this page, check the address and the network at {name}, then "
        "open the address again.</div>\n"
        f"{struck}"
        '<div class="row"><a class="button ghost" href="#compare">Compare again</a></div>\n'
        "</section>\n"
    )


def _code(
    main: MainFacts, notice: PageNotice | None, locked: int, device_name: str, compare_href: str
) -> str:
    name = _e(main.name)
    off = " disabled" if locked > 0 else ""
    wait = f'<span class="off">Pair is off for {locked} s.</span>' if locked > 0 else ""
    return (
        '<section class="card" aria-labelledby="matched-title">\n'
        '<h2 id="matched-title">1. Compare the fingerprint</h2>\n'
        '<div class="row"><span class="badge ok">They match</span>'
        f'<span class="muted">You compared it with {name}\'s own console.</span>'
        f'<a class="button ghost" href="{compare_href}">Compare again</a></div>\n'
        "</section>\n"
        '<section class="card" aria-labelledby="code-title">\n'
        '<h2 id="code-title">2. Type the code</h2>\n'
        f"<p>On {name}'s Devices page the code is shown in large type, ABCD-EFGH. It works once "
        "and for a few minutes. Or make one at the main's console with "
        "<code>vth remote pair --scope operator</code>.</p>\n"
        f'<form method="post" action="{LAPTOP_PAIR_PATH}">\n'
        '<label for="code">Pairing code</label>\n'
        '<input id="code" name="code" required autocomplete="one-time-code" '
        'autocapitalize="characters" spellcheck="false" maxlength="32" placeholder="ABCD-EFGH" '
        f'aria-describedby="code-hint"{off}>\n'
        '<span class="hint" id="code-hint">8 characters; the dash may be left out.</span>\n'
        '<label for="device_name">Name of this laptop</label>\n'
        '<input id="device_name" name="device_name" required maxlength="64" '
        f'value="{_e(device_name)}" aria-describedby="name-hint"{off}>\n'
        f'<span class="hint" id="name-hint">How {name} lists it under Devices.</span>\n'
        f"{_notice(notice) if notice else ''}"
        f'<div class="row"><button type="submit"{off}>Pair</button>{wait}</div>\n'
        "</form>\n"
        "</section>\n"
    )


def _side(main: MainFacts) -> str:
    may = "".join(f"<li>{_e(item)}</li>" for item in MAY)
    never = "".join(f"<li>{_e(item)}</li>" for item in NEVER)
    return (
        '<aside class="card" aria-labelledby="scope-title">\n'
        '<h2 id="scope-title">What this laptop may do</h2>\n'
        '<p>Scope <span class="badge info">operator</span></p>\n'
        f"<p><strong>It may</strong></p><ul>{may}</ul>\n"
        f"<p><strong>Never</strong></p><ul>{never}</ul>\n"
        f'<p class="muted">Live trading, accounts and keys stay on {_e(main.name)}. Pairing and '
        "revoking are done only at the main's own console.</p>\n"
        "</aside>\n"
    )


def _document(title: str, body: str, style: str = "", refresh: str = "") -> bytes:
    page = (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"{refresh}"
        f"<title>{_e(title)}</title>\n"
        f"<style>{_STYLE}{style}</style>\n"
        "</head>\n"
        "<body>\n"
        "<main>\n"
        f"{body}"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )
    return page.encode("utf-8")


def render_laptop_page(
    main: MainFacts,
    *,
    notice: PageNotice | None = None,
    matched: bool = False,
    locked: int = 0,
    device_name: str = DEFAULT_NAME,
) -> bytes:
    """The pairing page. It opens on the compare step, or on the code step when ``matched`` (the
    answer to a sent form: the person pressed They match before). ``notice`` is shown above the
    steps, or by the Pair button when ``matched``. While ``locked`` seconds remain, Pair is off and
    the page loads itself again when they are over."""
    title = f"Pair this laptop with {main.name}"
    first, a, b = ("match", "differ", "compare") if matched else ("compare", "differ", "match")
    compare_href = "#compare"
    steps = {
        "compare": _compare(main),
        "differ": _differ(main),
        "match": _code(main, notice if matched else None, locked, device_name, compare_href),
    }
    sections = "".join(f'<div id="{step}">\n{steps[step]}</div>\n' for step in (a, b, first))
    top = _notice(notice) if notice and not matched else ""
    refresh = ""
    if locked > 0:
        again = f"{LAPTOP_PAIR_PATH}#match" if matched else LAPTOP_PAIR_PATH
        refresh = f'<meta http-equiv="refresh" content="{locked}; url={again}">\n'
    body = (
        f"<h1>{_e(title)}</h1>\n"
        f'<p class="sub">This browser has no token for {_e(main.name)} yet. Pair it once; then '
        "it opens the main as a remote.</p>\n"
        f"{top}"
        f'<div class="cols"><div>\n{sections}</div>\n{_side(main)}</div>\n'
    )
    return _document(title, body, _STEP_STYLE.format(a=a, b=b, first=first), refresh)


def render_paired_page(main: MainFacts, device_name: str) -> bytes:
    """The last step: the laptop is paired and holds its token in a cookie no script reads."""
    name = _e(main.name)
    title = f"This laptop is paired with {main.name}"
    body = (
        f"<h1>{_e(title)}</h1>\n"
        '<div class="cols"><div>\n'
        '<section class="card ok" aria-labelledby="paired-title">\n'
        '<div class="row"><h2 id="paired-title" class="flat">Paired</h2>'
        '<span class="badge info">operator</span></div>\n'
        f"<p>{name} lists it under Devices as {_e(device_name)}. The token is kept in this "
        f"browser for {name} only and is never shown.</p>\n"
        f'<div class="row"><a class="button" href="/">Open {name}</a></div>\n'
        "</section>\n"
        f"</div>\n{_side(main)}</div>\n"
    )
    return _document(title, body)

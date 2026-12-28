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

The page is in English and in Vietnamese: both texts are in it and a choice at the top shows one
(two radio buttons and CSS), so the choice sends no request either. The colours, sizes and fonts are
the web UI's own tokens, written by hand in ``laptop_style.py``. The wait counts
down with a CSS counter, and the page says in its own words when the code is empty.

No script, no external resource and nothing taken from the request except a laptop name that
passed the server's check. The rest comes from the server's own configuration.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Literal

from vector_trading.server.laptop_style import STEP_STYLE, STYLE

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
    ("Run backtests and optimizations", "Chạy backtest và tối ưu"),
    ("Download data that needs no broker login", "Tải dữ liệu không cần đăng nhập broker"),
    ("Start and stop paper trading", "Bật và tắt paper trading"),
    ("Make and change schedules", "Tạo và sửa lịch chạy"),
    ("Halt an account (connectors halt)", "Halt một tài khoản (connectors halt)"),
)
NEVER = (
    ("Run live trading", "Chạy giao dịch live"),
    ("See or change accounts and keys", "Xem hay sửa tài khoản và khóa"),
    ("Pair, revoke or manage devices and workers", "Ghép, thu hồi hay quản lý thiết bị và worker"),
)

#: The Vietnamese of the server's own notices (``remote_access.py``), a value per group. A notice
#: that no row matches is shown in English in both languages.
_NOTICES_VI: tuple[tuple[str, str], ...] = tuple(
    (rf"\A{pattern}\Z", vi)
    for pattern, vi in (
        (r"Too many tries: wait (\d+) s", r"Thử quá nhiều lần: chờ \1 giây"),
        (
            r"(.+) takes no code until the wait is over; this page loads again then\. "
            r"Make a new code on .+ and type it here\.",
            r"\1 không nhận mã cho đến khi hết thời gian chờ; khi đó trang này tự tải lại. "
            r"Tạo mã mới trên \1 và nhập ở đây.",
        ),
        (r"The code was used already", r"Mã đã được dùng"),
        (
            r"A code works once\. Make a new one on (.+)'s Devices page, or with: (.+)",
            r"Mỗi mã chỉ dùng một lần. Tạo mã mới trên trang Thiết bị của \1, hoặc bằng: \2",
        ),
        (r"The code expired", r"Mã đã hết hạn"),
        (
            r"A code works once and for a few minutes\. Make a new one on (.+)'s Devices page, "
            r"or with: (.+)",
            r"Mỗi mã dùng một lần và trong vài phút. Tạo mã mới trên trang Thiết bị của \1, "
            r"hoặc bằng: \2",
        ),
        (r"The code is wrong", r"Mã không đúng"),
        (
            r"(\d+) (?:try|tries) left before (.+) stops taking codes for a minute\. Read the "
            r"code again on .+'s Devices page, or make a new one with: (.+)",
            r"Còn \1 lần thử trước khi \2 ngừng nhận mã trong một phút. Đọc lại mã trên trang "
            r"Thiết bị của \2, hoặc tạo mã mới bằng: \3",
        ),
        (r"This laptop must pair again", r"Laptop này phải ghép lại"),
        (r"Nothing was paired", r"Chưa ghép gì"),
        (r"Stop: do not pair", r"Dừng lại: đừng ghép"),
        (r"No fingerprint to compare", r"Không có fingerprint để so khớp"),
        (
            r"This address is plain HTTP, so nothing proves which machine answers\. "
            r"Use the main's VPN address\.",
            r"Địa chỉ này là HTTP thường, nên không gì chứng minh máy nào đang trả lời. "
            r"Hãy dùng địa chỉ VPN của máy chính.",
        ),
    )
)

DEFAULT_NAME = "Laptop"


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


def _t(en: str, vi: str) -> str:
    """A text of the page in both languages, HTML: the choice at the top shows one of them."""
    return f'<span class="en">{en}</span><span class="vi" lang="vi">{vi}</span>'


def _notice_text(text: str) -> str:
    """A notice's own words, plain text, in both languages when the Vietnamese is known."""
    for pattern, vi in _NOTICES_VI:
        found = re.match(pattern, text)
        if found:
            return _t(_e(text), _e(found.expand(vi)))
    return _e(text)


def _notice(notice: PageNotice, alert: bool = True) -> str:
    tone = " danger" if notice.tone == "danger" else ""
    role = ' role="alert"' if alert else ""
    return (
        f'<div class="notice{tone}"{role}><strong>{_notice_text(notice.title)}</strong>'
        f"{_notice_text(notice.body)}</div>\n"
    )


def _fingerprint(label: str, fingerprint: str, struck: bool = False) -> str:
    """The groups in rows of four; ``label`` is HTML."""
    groups = fingerprint_groups(fingerprint)
    rows = []
    for at in range(0, len(groups), 4):
        cells = "".join(f"<span>{group}</span>" for group in groups[at : at + 4])
        rows.append(f'<div><span class="n">{at // 4 + 1}</span>{cells}</div>')
    struck_class = " struck" if struck else ""
    return (
        f'<figure class="fp{struck_class}"><figcaption>{label}</figcaption>'
        f'<span class="whole" translate="no">{":".join(groups)}</span>'
        f'<div class="groups" translate="no" aria-hidden="true">{"".join(rows)}</div>'
        "</figure>\n"
    )


def _compare(main: MainFacts) -> str:
    name, address = _e(main.name), _e(main.address)
    if main.fingerprint:
        label = _t(
            f"Fingerprint of the certificate served at {address}",
            f"Fingerprint của chứng chỉ được phục vụ tại {address}",
        )
        hint = _t(
            "For the strongest check, open the certificate from the padlock in this browser's "
            "address bar: its SHA-256 fingerprint must be the same too.",
            "Để kiểm tra chắc chắn nhất, mở chứng chỉ từ biểu tượng ổ khóa trên thanh địa chỉ của "
            "trình duyệt: fingerprint SHA-256 của nó cũng phải giống như vậy.",
        )
        shown = _fingerprint(label, main.fingerprint) + f'<p class="hint">{hint}</p>\n'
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
            (_t("Main", "Máy chính"), main.name),
            (_t("Address", "Địa chỉ"), main.address),
            (_t("Network", "Mạng"), main.network),
            (_t("Version", "Phiên bản"), main.version),
        )
    )
    how = _t(
        f"On {name} itself, open Devices and press Pair a new device, Laptop. It shows its "
        "certificate's fingerprint. Compare it, row by row, with the one below. Go on only if "
        "every group is the same.",
        f"Trên chính {name}, mở Thiết bị và bấm Ghép thiết bị mới, Laptop. Máy hiện fingerprint "
        "chứng chỉ của nó. So từng dòng với fingerprint bên dưới. Chỉ tiếp tục khi mọi nhóm đều "
        "giống nhau.",
    )
    first = _t(
        "Compare the fingerprint first: the code is typed only into a main you have checked.",
        "So khớp fingerprint trước: chỉ nhập mã vào máy chính bạn đã kiểm tra.",
    )
    return (
        '<section class="card" aria-labelledby="compare-title">\n'
        f'<h2 id="compare-title">1. {_COMPARE}</h2>\n'
        f"<p>{how}</p>\n"
        f"{shown}<dl>{facts}</dl>\n"
        f'<div class="row"><a class="button danger" href="#differ">'
        f"{_t('They differ', 'Khác nhau')}</a>"
        f'<a class="button" href="#match">{_MATCH}</a></div>\n'
        "</section>\n"
        '<section class="card" aria-labelledby="code-first-title">\n'
        f'<h2 id="code-first-title">2. {_TYPE}</h2>\n'
        f'<p class="muted">{first}</p>\n'
        "</section>\n"
    )


def _differ(main: MainFacts) -> str:
    name, address = _e(main.name), _e(main.address)
    struck = ""
    if main.fingerprint:
        label = _t(
            "The fingerprint served here (do not trust it)",
            "Fingerprint được phục vụ ở đây (đừng tin nó)",
        )
        struck = _fingerprint(label, main.fingerprint, True)
    why = _t(
        f"The fingerprint served at {address} is not the one at {name}'s own console. Something "
        "else may be answering at this address. Nothing was sent and no token was kept. Close "
        f"this page, check the address and the network at {name}, then open the address again.",
        f"Fingerprint được phục vụ tại {address} không phải fingerprint trên console của {name}. "
        "Có thể một máy khác đang trả lời ở địa chỉ này. Chưa gửi gì và không giữ token nào. "
        f"Đóng trang này, kiểm tra địa chỉ và mạng tại {name}, rồi mở lại địa chỉ.",
    )
    return (
        '<section class="card" aria-labelledby="differ-title">\n'
        f'<h2 id="differ-title">1. {_COMPARE}</h2>\n'
        f'<div class="notice danger"><strong>{_notice_text("Stop: do not pair")}</strong>'
        f"{why}</div>\n"
        f"{struck}"
        f'<div class="row"><a class="button ghost" href="#compare">{_AGAIN}</a></div>\n'
        "</section>\n"
    )


def _code(
    main: MainFacts, notice: PageNotice | None, locked: int, device_name: str, compare_href: str
) -> str:
    name = _e(main.name)
    off = " disabled" if locked > 0 else ""
    wait = ""
    if locked > 0:
        # The counter is drawn only: a screen reader gets the seconds the page was made with.
        left = f'<span class="left" style="--left: {locked}; --wait: {locked}s"></span>'
        said = _t(f"Pair is off for {locked} s.", f"Tạm khóa Ghép trong {locked} giây.")
        drawn = _t(f"Pair is off for {left} s.", f"Tạm khóa Ghép trong {left} giây.")
        wait = (
            f'<span class="whole">{said}</span><span class="off" aria-hidden="true">{drawn}</span>'
        )
    compared = _t(
        f"You compared it with {name}'s own console.",
        f"Bạn đã so khớp với console của chính {name}.",
    )
    where = _t(
        f"On {name}'s Devices page the code is shown in large type, ABCD-EFGH. It works once and "
        "for a few minutes. Or make one at the main's console with "
        "<code>vth remote pair --scope operator</code>.",
        f"Trên trang Thiết bị của {name}, mã hiện chữ lớn, ABCD-EFGH. Mã dùng một lần và trong "
        "vài phút. Hoặc tạo mã tại console của máy chính bằng "
        "<code>vth remote pair --scope operator</code>.",
    )
    hint = _t("8 characters; the dash may be left out.", "8 ký tự; có thể bỏ dấu gạch.")
    empty = _t(
        "Type the 8-character code shown on the main.", "Nhập mã 8 ký tự hiện trên máy chính."
    )
    listed = _t(
        f"How {name} lists it under Devices.", f"Tên {name} dùng để liệt kê nó trong Thiết bị."
    )
    unnamed = _t("Give this laptop a name.", "Hãy đặt tên cho laptop này.")
    return (
        '<section class="card" aria-labelledby="matched-title">\n'
        f'<h2 id="matched-title">1. {_COMPARE}</h2>\n'
        f'<div class="row"><span class="badge ok">{_MATCH}</span>'
        f'<span class="muted">{compared}</span>'
        f'<a class="button ghost" href="{compare_href}">{_AGAIN}</a></div>\n'
        "</section>\n"
        '<section class="card" aria-labelledby="code-title">\n'
        f'<h2 id="code-title">2. {_TYPE}</h2>\n'
        f"<p>{where}</p>\n"
        f'<form method="post" action="{LAPTOP_PAIR_PATH}">\n'
        f'<label for="code">{_t("Pairing code", "Mã ghép nối")}</label>\n'
        '<div><input type="text" id="code" name="code" required autocomplete="one-time-code" '
        'autocapitalize="characters" spellcheck="false" maxlength="32" placeholder="ABCD-EFGH" '
        f'aria-describedby="code-hint code-problem"{off}>\n'
        f'<span class="hint" id="code-hint">{hint}</span>'
        f'<span class="problem" id="code-problem">{empty}</span></div>\n'
        f'<label for="device_name">{_t("Name of this laptop", "Tên của laptop này")}</label>\n'
        '<div><input type="text" id="device_name" name="device_name" required maxlength="64" '
        f'value="{_e(device_name)}" aria-describedby="name-hint name-problem"{off}>\n'
        f'<span class="hint" id="name-hint">{listed}</span>'
        f'<span class="problem" id="name-problem">{unnamed}</span></div>\n'
        f"{_notice(notice) if notice else ''}"
        f'<div class="row"><button type="submit"{off}>{_t("Pair", "Ghép")}</button>{wait}</div>\n'
        "</form>\n"
        "</section>\n"
    )


def _side(main: MainFacts) -> str:
    name = _e(main.name)
    may = "".join(f"<li>{_t(_e(en), _e(vi))}</li>" for en, vi in MAY)
    never = "".join(f"<li>{_t(_e(en), _e(vi))}</li>" for en, vi in NEVER)
    stays = _t(
        f"Live trading, accounts and keys stay on {name}. Pairing and revoking are done only at "
        "the main's own console.",
        f"Giao dịch live, tài khoản và khóa ở lại trên {name}. Ghép và thu hồi chỉ làm tại console "
        "của chính máy chính.",
    )
    return (
        '<aside class="card" aria-labelledby="scope-title">\n'
        f'<h2 id="scope-title">{_t("What this laptop may do", "Laptop này được làm gì")}</h2>\n'
        f'<p>{_t("Scope", "Phạm vi")} <span class="badge info">operator</span></p>\n'
        f"<p><strong>{_t('It may', 'Được phép')}</strong></p><ul>{may}</ul>\n"
        f"<p><strong>{_t('Never', 'Không bao giờ')}</strong></p><ul>{never}</ul>\n"
        f'<p class="muted">{stays}</p>\n'
        "</aside>\n"
    )


_COMPARE = _t("Compare the fingerprint", "So khớp fingerprint")
_TYPE = _t("Type the code", "Nhập mã")
_MATCH = _t("They match", "Khớp")
_AGAIN = _t("Compare again", "So khớp lại")

_LANGUAGES = (
    '<div class="lang" role="radiogroup" aria-label="Language">'
    '<input type="radio" name="lang" id="lang-en" checked><label for="lang-en">English</label>'
    '<input type="radio" name="lang" id="lang-vi">'
    '<label for="lang-vi" lang="vi">Tiếng Việt</label></div>\n'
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
        f"<style>{STYLE}{style}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{_LANGUAGES}"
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
    once = _t(
        f"This browser has no token for {_e(main.name)} yet. Pair it once; then it opens the main "
        "as a remote.",
        f"Trình duyệt này chưa có token của {_e(main.name)}. Ghép một lần; sau đó nó mở máy chính "
        "như một máy từ xa.",
    )
    body = (
        f"<h1>{_t(_e(title), f'Ghép laptop này với {_e(main.name)}')}</h1>\n"
        f'<p class="sub">{once}</p>\n'
        f"{top}"
        f'<div class="cols"><div>\n{sections}</div>\n{_side(main)}</div>\n'
    )
    return _document(title, body, STEP_STYLE.format(a=a, b=b, first=first), refresh)


def render_paired_page(main: MainFacts, device_name: str) -> bytes:
    """The last step: the laptop is paired and holds its token in a cookie no script reads."""
    name = _e(main.name)
    title = f"This laptop is paired with {main.name}"
    device = _e(device_name)
    into = _t(f"Open {name}", f"Mở {name}")
    listed = _t(
        f"{name} lists it under Devices as {device}. The token is kept in this browser for {name} "
        "only and is never shown.",
        f"{name} liệt kê nó trong Thiết bị với tên {device}. Token được giữ trong trình duyệt này "
        f"chỉ cho {name} và không bao giờ hiện ra.",
    )
    body = (
        f"<h1>{_t(_e(title), f'Laptop này đã được ghép với {name}')}</h1>\n"
        '<div class="cols"><div>\n'
        '<section class="card ok" aria-labelledby="paired-title">\n'
        '<div class="row"><h2 id="paired-title" class="flat">'
        f"{_t('Paired', 'Đã ghép')}</h2>"
        '<span class="badge info">operator</span></div>\n'
        f"<p>{listed}</p>\n"
        f'<div class="row"><a class="button" href="/">{into}</a></div>\n'
        "</section>\n"
        f"</div>\n{_side(main)}</div>\n"
    )
    return _document(title, body)

"""QR block rendering for pairing links (Spec 30 §5.8)."""

from __future__ import annotations

import segno


def render(link: str) -> str:
    """Encode link into a terminal-friendly QR code (Spec 30 §5.8).

    Uses error correction level M in byte mode. Draws two module rows per text line
    with █, ▀, ▄ and space, a quiet zone of 2 modules, light modules as ink (so
    the code reads dark-on-light on a dark terminal).
    """
    qr = segno.make(link, error="m", boost_error=False)
    rows = [list(r) for r in qr.matrix_iter(border=2)]
    if len(rows) % 2 != 0:
        rows.append([0] * len(rows[0]))

    lines: list[str] = []
    for y in range(0, len(rows), 2):
        top_row = rows[y]
        bot_row = rows[y + 1]
        line_chars: list[str] = []
        for top, bot in zip(top_row, bot_row, strict=True):
            # Light modules as ink (top == 0 is light, bot == 0 is light)
            top_ink = top == 0
            bot_ink = bot == 0
            if top_ink and bot_ink:
                line_chars.append("█")
            elif top_ink and not bot_ink:
                line_chars.append("▀")
            elif not top_ink and bot_ink:
                line_chars.append("▄")
            else:
                line_chars.append(" ")
        lines.append("".join(line_chars))
    return "\n".join(lines)


__all__ = ["render"]

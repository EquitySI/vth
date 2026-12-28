"""The stylesheet of the page that pairs a laptop (``laptop_page.py``).

The colours, sizes and fonts are the web UI's own tokens (``web/src/design/tokens/tokens.ts``),
written here by hand, because the page may load no file of the web UI before the laptop is paired.
"""

from __future__ import annotations

__all__ = ["STEP_STYLE", "STYLE"]

STYLE = """
:root {
  color-scheme: light dark;
  --bg: #ffffff;
  --panel: #ffffff;
  --panel2: #f6f6f6;
  --line: #e4e4e4;
  --line-strong: #878787;
  --text: #1a1a1a;
  --muted: #595959;
  --link: #1b57c0;
  --focus: #2563eb;
  --primary: #1f1f1f;
  --on-primary: #ffffff;
  --good: #0e9a58;
  --good-text: #0a7440;
  --good-tint: #e5f5ec;
  --bad: #d63c3f;
  --bad-text: #b22427;
  --bad-tint: #fcebeb;
  --warn: #b9780b;
  --warn-text: #855300;
  --warn-tint: #fbf1dc;
  --info-tint: #e8effc;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #161616;
    --panel: #1b1b1b;
    --panel2: #242424;
    --line: #2e2e2e;
    --line-strong: #6e6e6e;
    --text: #ececec;
    --muted: #a3a3a3;
    --link: #7cacf8;
    --focus: #7cacf8;
    --primary: #ececec;
    --on-primary: #161616;
    --good: #4ac786;
    --good-text: #4ac786;
    --good-tint: #17271e;
    --bad: #f4787a;
    --bad-text: #f4787a;
    --bad-tint: #2f1b1c;
    --warn: #e5b454;
    --warn-text: #e5b454;
    --warn-tint: #2b2415;
    --info-tint: #182335;
  }
}
body {
  font: 400 13px/1.45 "Inter Variable", system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans",
    sans-serif;
  max-width: 1024px;
  margin: 0 auto;
  padding: 24px 16px;
  background: var(--bg);
  color: var(--text);
}
h1 { font-size: 22px; line-height: 1.25; font-weight: 600; margin: 0 0 4px; }
h1 { overflow-wrap: anywhere; }
h2 { font-size: 14px; line-height: 1.25; font-weight: 600; margin: 0 0 12px; }
p { margin: 8px 0; }
h2.flat { margin: 0; }
.sub, .muted { color: var(--muted); }
.cols { display: grid; gap: 16px; margin-top: 24px; }
@media (min-width: 900px) { .cols { grid-template-columns: 3fr 2fr; align-items: start; } }
.card {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.card.ok { border-color: var(--good); }
.notice {
  border: 1px solid var(--warn);
  background: var(--warn-tint);
  padding: 8px 12px;
  border-radius: 6px;
  margin: 12px 0;
}
.notice.danger { border-color: var(--bad); background: var(--bad-tint); }
.notice strong { display: block; font-weight: 600; color: var(--warn-text); }
.notice.danger strong { color: var(--bad-text); }
.badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 500;
}
.badge.ok { color: var(--good-text); background: var(--good-tint); }
.badge.info { color: var(--link); background: var(--info-tint); }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; margin: 12px 0; }
dt { color: var(--muted); }
dd { margin: 0; overflow-wrap: anywhere; }
dd, code, .groups, input#code {
  font-family: ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
}
figure.fp { margin: 12px 0; padding: 12px; background: var(--panel2); border-radius: 6px; }
figure.fp figcaption { font-size: 12px; color: var(--muted); margin-bottom: 8px; }
figure.fp.struck .groups { text-decoration: line-through; opacity: 0.55; }
.groups { font-size: 16px; direction: ltr; }
.groups div { display: flex; gap: 12px; }
.groups .n { color: var(--muted); min-width: 24px; text-align: right; }
.whole, .lang input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
label { display: block; margin-top: 12px; font-weight: 500; }
.hint { font-size: 12px; color: var(--muted); }
input[type="text"] {
  display: block;
  box-sizing: border-box;
  width: 100%;
  max-width: 400px;
  min-height: 28px;
  padding: 4px 8px;
  margin-top: 4px;
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  background: var(--bg);
  color: var(--text);
  font-size: 13px;
}
input#code { font-size: 16px; letter-spacing: 0.1em; }
.problem { display: none; font-size: 12px; color: var(--bad-text); }
input:user-invalid { border-color: var(--bad); }
input:user-invalid ~ .problem { display: block; }
input:user-invalid ~ .hint { display: none; }
a.button, button {
  display: inline-block;
  box-sizing: border-box;
  min-height: 28px;
  padding: 4px 12px;
  border: 1px solid var(--primary);
  border-radius: 6px;
  background: var(--primary);
  color: var(--on-primary);
  font: inherit;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
}
a.button.danger { background: transparent; color: var(--bad-text); border-color: var(--bad); }
a.button.ghost { background: transparent; color: var(--link); border-color: transparent; }
button:disabled { opacity: 0.5; cursor: not-allowed; }
:focus-visible, .lang input:focus-visible + label {
  outline: 2px solid var(--focus);
  outline-offset: 1px;
}
.off { color: var(--warn-text); font-variant-numeric: tabular-nums; }
ul { margin: 4px 0 12px; padding-left: 20px; }
code { overflow-wrap: anywhere; }
@media (pointer: coarse) { a.button, button, input[type="text"], .lang label { min-height: 44px; } }

/* English and Vietnamese are both in the page: the choice shows one of them. */
.lang { display: flex; gap: 4px; justify-content: flex-end; }
.lang label { margin: 0; padding: 4px 8px; border-radius: 6px; cursor: pointer; }
.lang label { color: var(--muted); }
.lang input:checked + label { background: var(--panel2); color: var(--text); }
body:has(#lang-en:checked) .vi, body:has(#lang-vi:checked) .en { display: none; }
@supports not selector(:has(a)) { .vi, .lang { display: none; } }

/* The seconds left count down by themselves; an older browser keeps the number it got. */
@property --left { syntax: "<integer>"; inherits: false; initial-value: 0; }
@keyframes countdown { to { --left: 0; } }
.left { counter-reset: left var(--left); }
@supports (transition-behavior: allow-discrete) {
  .left { animation: countdown var(--wait) linear forwards; }
}
.left::after { content: counter(left); }
"""

# The step the page opens on is last; the other two show only while targeted, and hide it then.
STEP_STYLE = """
#{a}, #{b} {{ display: none; }}
#{a}:target, #{b}:target {{ display: block; }}
#{a}:target ~ #{first}, #{b}:target ~ #{first} {{ display: none; }}
"""

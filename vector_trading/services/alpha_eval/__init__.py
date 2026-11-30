"""Evaluating the alpha files a chat turn changed (Spec 29 section 9).

When a person has turned the switch on, a turn that changed an alpha file gets records in
``chat.sqlite3`` and a detached supervisor runs a check and two backtests per record, each step
in its own child process with its own limits. This is not a sandbox: the alpha code runs as the
person.
"""

__all__: list[str] = []

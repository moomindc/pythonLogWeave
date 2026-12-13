r"""
Writing TOML scalars by hand -- SPEC 12.1, 12.3.

`tomllib` is read-only, so every TOML file this application writes is emitted
by hand. That is a deliberate choice rather than an omission: it keeps the
dependency list at `PySide6` and `numpy` (SPEC 16.2), and the files involved are
small and flat enough that a writer is a page of escaping rules rather than a
library.

**This module exists so there is exactly one of those pages.** Profiles
(`profile/toml_io.py`) and shared rule sets (`highlight/toml_io.py`) both write
TOML, and the escaping is the part that is easy to get subtly wrong and hard to
notice: a path written with single backslashes in a basic string is not an
error, it is a *different path*. Two copies of these rules would eventually
disagree, and the symptom would be a file one half of the application can read
and the other cannot.

It is a top-level module rather than something under `profile/`, because
`highlight` must not import `profile` -- a rule set knows nothing about
sessions, and the dependency would run the wrong way.
"""

from __future__ import annotations


def string(text) -> str:
    r"""
    A TOML string, escaped by hand.

    A Windows path is written as a **literal** string (`'C:\logs\a.log'`)
    rather than a basic one. Both are valid TOML and `tomllib` reads either,
    but a basic string has to double every separator -- `"C:\\logs\\a.log"` --
    and FR-53 asks for a file a person can read and diff. A doubled path is the
    first thing a reader would try to "fix", and a diff of two of them is
    unreadable.

    Anything carrying a single quote of its own, or a control character, goes
    back to a basic string: a literal string has no escapes at all, so there
    would be no way to write it.
    """
    text = str(text)
    if ("\\" in text and "'" not in text
            and not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)):
        return f"'{text}'"
    out = []
    for ch in text:
        if ch in ('"', "\\"):
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def boolean(value: bool) -> str:
    return "true" if value else "false"


def array(values) -> str:
    return "[" + ", ".join(string(v) for v in values) + "]"


def value(raw) -> str:
    """
    Any scalar this application writes, as TOML.

    `bool` is tested before `int` on purpose: `bool` is a subclass of `int` in
    Python, so the obvious order writes `true` as `1`, and a reader that
    insists on a real boolean -- which both readers here do, to catch hand
    edits -- would then reject the file the application had just written.
    """
    if isinstance(raw, bool):
        return boolean(raw)
    if isinstance(raw, (int, float)):
        return str(raw)
    if isinstance(raw, (list, tuple)):
        return array(raw)
    return string(raw)

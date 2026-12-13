"""
Sharing a rule set as TOML -- FR-31, SPEC 10.1 and 12.3.

This is the feature `settings.toml` turned into. SPEC 12.3 set out to build a
global preference file and then found that every *user* of it belonged
somewhere else: view preferences in `QSettings`, where "this reader's font is
13pt" belongs, and a profile's rules in the profile, next to the files they
describe. What was left over was the one thing neither store can do --
**sharing a rule set without sharing a session** -- so that is what this is: an
import and an export, not a second store with its own precedence rules against
the first.

The point is a file a team can review. A rule set in the Windows registry
cannot be put in a pull request, and a profile carries absolute paths to one
machine's logs (SPEC 12.1), so neither travels. A flat TOML file of
`[[rule]]` tables does, and it diffs line by line.

## One rule schema, three stores

`store.rules_to_dicts` and `store.rules_from_dicts` do the conversion, exactly
as they do for the JSON in `QSettings` and for a profile's
`[[highlight.rule]]` tables. This module only turns those rows into TOML text
and back. That split is deliberate: three stores that each decided for
themselves what a rule contains would drift, and the symptom would be a rule
that survives a restart but not an export.

## Nothing here trusts what it reads

An imported file comes from someone else, which is a stronger reason to be
careful than the hand-editability that already makes `store` defensive. A rule
that cannot be read is dropped **with a reason** and the rest are kept, so one
bad regex in a colleague's file does not cost the other forty-nine -- the same
posture as `Ruleset.rejected`. `loads` therefore returns what it could make
*and* what it complained about, and never raises on content.

Writing is by hand because `tomllib` is read-only; the escaping lives in
`logweave.tomlwrite`, shared with the profile writer.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from .. import tomlwrite
from . import store
from .rules import HighlightRule

FORMAT_VERSION = 1
"""
Schema version, written and checked.

Separate from `store.VERSION` on purpose: that one versions the JSON blob in
the registry, this one versions a file that leaves the machine. They happen to
agree today and there is no reason they always will -- a change to the registry
layout need not break a file a team has in version control, and the reverse.
"""

SUFFIX = ".toml"
"""
A plain `.toml`, not a private extension like the profile's `.lwprofile`.

The whole purpose is review: `.toml` is what a forge syntax-highlights in a
diff and what an editor already knows how to indent. A bespoke suffix would
buy file-association tidiness at the cost of the one thing this format exists
for.
"""

FILE_FILTER = f"LogWeave rule sets (*{SUFFIX});;All files (*)"
DEFAULT_NAME = f"logweave-rules{SUFFIX}"

HEADER = """\
# A LogWeave rule set -- patterns to colour, and how.
#
# Made to be shared and reviewed: no paths, no machine-specific settings, and
# nothing about any particular log. Importing adds these rules to your own;
# exporting writes the rules you have, in order.
#
# `priority` breaks overlaps, higher first, then the order below. A rule with
# `scope = "match"` colours only what it matched; the default colours the whole
# line. `on_strips = true` also marks the minimap and the timeline, which costs
# one pass over every open file -- worth it for what you are hunting, not for
# everything.
#
# Exporting over this file rewrites it in this order and does not keep comments
# you add.
"""


def dumps(rules, *, name: str = "") -> str:
    """
    A rule set as TOML text.

    `name` is what the set is called, not what the file is called -- it is for
    a reader opening a diff of several of these to see which one they are
    looking at. Omitted when empty rather than written blank, because an empty
    key reads as a set whose name is "" rather than one that was never named.
    """
    # `HEADER` ends in a newline of its own, so it is joined without a blank
    # line after it -- `"\n".join` would otherwise leave two.
    out = [HEADER.rstrip("\n"), "", f"format_version = {FORMAT_VERSION}"]
    if name:
        out.append(f"name = {tomlwrite.string(name)}")

    for row in store.rules_to_dicts(rules):
        out.append("")
        out.append("[[rule]]")
        for field in store.FIELD_ORDER:
            if field in row:
                out.append(f"{field} = {tomlwrite.value(row[field])}")
    return "\n".join(out) + "\n"


def loads(text: str) -> tuple[list[HighlightRule], list[str]]:
    """
    Rules from TOML text, plus a complaint for every rule dropped.

    Never raises on content. A file that is not TOML at all, a file written by
    a later version, and a file with no rules in it are all reported the same
    way -- as notes against an empty list -- because the caller's job is the
    same in every case: say so, and change nothing.
    """
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return [], [f"not a readable TOML file: {exc}"]
    except (ValueError, TypeError) as exc:            # pragma: no cover
        return [], [f"could not be read: {exc}"]

    version = data.get("format_version")
    if isinstance(version, int) and not isinstance(version, bool):
        if version > FORMAT_VERSION:
            # Refused rather than guessed at: a field this version knows may
            # mean something else in the version that wrote it, and applying
            # the old meaning to a colleague's rules is worse than declining.
            return [], [f"written by a later version of LogWeave "
                        f"(format {version}; this build reads "
                        f"{FORMAT_VERSION})"]

    raw = data.get("rule")
    if raw is None:
        return [], ["no rules in the file"]
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        return [], ["the file's `rule` is not a list of [[rule]] tables"]

    rules, notes = store.rules_from_dicts(raw)
    if not rules and not notes:
        notes.append("no rules in the file")
    return rules, notes


def name_of(text: str) -> str:
    """
    The set's own name, or "" -- read without caring whether the rest parses.

    Used to label what was imported, so it has to answer for a file whose
    rules were all rejected as well as for a good one.
    """
    try:
        raw = tomllib.loads(text).get("name")
    except (tomllib.TOMLDecodeError, ValueError, TypeError):
        return ""
    return raw.strip() if isinstance(raw, str) else ""


def save(rules, path: Path | str, *, name: str = "") -> Path:
    """
    Write `rules` to `path`, adding the extension if it has none.

    Written whole and then moved into place, so an interrupted export leaves
    whatever was there before intact rather than half a file -- the same reason
    the profile writer does it, and it matters more here because the likely
    target is a working copy someone is about to commit.
    """
    path = Path(path)
    if not path.suffix:
        path = path.with_suffix(SUFFIX)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dumps(rules, name=name), encoding="utf-8", newline="\n")
    tmp.replace(path)
    return path


def load(path: Path | str) -> tuple[list[HighlightRule], list[str]]:
    """
    Rules from a file, plus a complaint for every rule dropped.

    An unreadable *file* is a note like any other, not an exception: import is
    something a reader does by hand from a dialog, and a missing or unreadable
    file is an ordinary outcome of picking the wrong one.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [f"{path.name} could not be read: "
                    f"{exc.strerror or exc}"]
    except UnicodeDecodeError:
        return [], [f"{path.name} is not UTF-8 text"]
    return loads(text)


def name_of_file(path: Path | str) -> str:
    """`name_of`, for a path. Returns "" for a file that cannot be read."""
    try:
        return name_of(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return ""

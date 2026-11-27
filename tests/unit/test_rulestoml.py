"""
Sharing a rule set as TOML -- FR-31, SPEC 10.1 and 12.3.

Two properties, and the second is the one worth the tests. A rule set written
here must come back exactly as written, because the file is the thing a team
reviews and a field that does not survive the trip is a review of something
other than what gets applied. And the file arrives from *someone else*, so
nothing in it may be able to stop the application opening a log: a rule that
cannot be read is dropped with a reason and the rest are kept.

The readable-file property gets tests of its own. The whole reason this format
is TOML rather than the JSON the registry holds is that a person reads it in a
diff, so "a Windows path does not come out double-backslashed" is a
requirement here and not a formatting preference.
"""

from __future__ import annotations

from logweave.highlight import store, toml_io
from logweave.highlight.rules import HighlightRule
from logweave.index.severity import Severity


def a_rule(**kw) -> HighlightRule:
    kw.setdefault("name", "timeouts")
    kw.setdefault("pattern", "timeout")
    return HighlightRule(**kw)


def round_trip(rules, **kw):
    back, notes = toml_io.loads(toml_io.dumps(rules, **kw))
    assert notes == [], notes
    return back


# ---------------------------------------------------------------------------
# the round trip
# ---------------------------------------------------------------------------


def test_a_rule_comes_back_exactly_as_written():
    rule = a_rule(fg="#ff8800", bg="#202020", bold=True, italic=True,
                  priority=7, scope="match", is_regex=True,
                  case_sensitive=True, word_boundary=True, on_strips=True,
                  severity=Severity.ERROR)
    assert round_trip([rule]) == [rule]


def test_order_survives_because_order_is_priority():
    """
    FR-31 breaks an overlap by priority and then by *list order*, so the order
    of the `[[rule]]` tables is part of the meaning of the file and not a
    presentation choice.
    """
    rules = [a_rule(name=f"r{i}", pattern=str(i)) for i in range(5)]
    assert [r.name for r in round_trip(rules)] == ["r0", "r1", "r2", "r3", "r4"]


def test_a_disabled_rule_stays_disabled():
    """
    The one bool here whose default is True, and so the one a writer that
    omitted every falsy value would lose -- a rule the reader had switched off
    would come back on, looking exactly like the switch had not worked.
    """
    assert round_trip([a_rule(enabled=False)])[0].enabled is False


def test_a_rule_at_its_defaults_mentions_almost_nothing():
    """
    Absent rather than spelled out, so a later version may change a default
    without every exported file pinning the old one -- and so a diff of two
    sets shows what differs rather than fourteen lines of identical scaffolding.
    """
    text = toml_io.dumps([a_rule()])
    # The body only: the header explains `priority` and `on_strips` in prose,
    # which is the point of the header.
    body = text[text.index("[[rule]]"):]
    assert "name =" in body
    assert "pattern =" in body
    for field in ("is_regex", "bold", "italic", "priority", "enabled",
                  "on_strips", "scope", "fg", "bg"):
        assert f"{field} =" not in body, field


def test_an_empty_set_is_still_a_valid_file():
    """
    Exporting before adding a rule is a thing that happens, and the file it
    writes has to be one the reader can import back rather than a parse error.
    """
    text = toml_io.dumps([])
    rules, notes = toml_io.loads(text)
    assert rules == []
    assert notes == ["no rules in the file"]


def test_the_set_can_carry_a_name():
    text = toml_io.dumps([a_rule()], name="Gateway triage")
    assert toml_io.name_of(text) == "Gateway triage"
    assert round_trip([a_rule()], name="Gateway triage") == [a_rule()]


def test_an_unnamed_set_omits_the_key_rather_than_writing_it_blank():
    """An empty `name` reads as a set called "", not one that was never named."""
    assert "name =" not in toml_io.dumps([], name="")
    assert toml_io.name_of(toml_io.dumps([], name="")) == ""


def test_severity_is_written_as_its_class_name():
    """
    Readable, and stable. The enum's *number* is three bits of an index layout
    (SPEC 10.2); writing it would make the file depend on an internal ordering
    and mean nothing to the person reviewing it.
    """
    text = toml_io.dumps([a_rule(severity=Severity.WARNING)])
    assert 'severity = "WARNING"' in text
    assert round_trip([a_rule(severity=Severity.WARNING)])[0].severity \
        == Severity.WARNING


# ---------------------------------------------------------------------------
# a file a person reads
# ---------------------------------------------------------------------------


def test_a_backslash_pattern_is_not_double_escaped():
    r"""
    The point of the format. `at [\w.]+\(` written as `at [\\w.]+\\(` is still
    the same regex to `tomllib`, and still unreadable in a pull request -- and
    a doubled backslash is the first thing a reviewer would try to "fix",
    which would then change the pattern.
    """
    pattern = r"at [\w.]+\("
    text = toml_io.dumps([a_rule(pattern=pattern, is_regex=True)])
    assert f"pattern = '{pattern}'" in text
    assert "\\\\" not in text
    assert round_trip([a_rule(pattern=pattern, is_regex=True)])[0].pattern \
        == pattern


def test_a_pattern_with_a_quote_of_its_own_still_round_trips():
    """
    A literal string has no escapes at all, so a pattern carrying a single
    quote cannot be written as one and has to fall back to a basic string.
    """
    pattern = "it's gone"
    assert round_trip([a_rule(pattern=pattern)])[0].pattern == pattern


def test_the_header_says_how_the_file_is_used():
    text = toml_io.dumps([a_rule()])
    assert text.startswith("#")
    assert "shared" in text or "share" in text.lower()
    # The two fields whose cost or meaning is not self-evident.
    assert "priority" in text
    assert "on_strips" in text


def test_the_file_starts_with_the_fields_a_reviewer_reads_first():
    body = toml_io.dumps([a_rule(fg="#fff", priority=3)])
    body = body[body.index("[[rule]]"):]
    assert body.index("name =") < body.index("pattern =") < body.index("fg =")


def test_the_field_order_is_the_schema_rather_than_a_second_list():
    """
    A field added to `store` must not be able to go missing from the shared
    file, which is what a hand-maintained order here would eventually allow.
    """
    assert set(store.FIELD_ORDER) == {*store._FIELDS, "severity"}


# ---------------------------------------------------------------------------
# nothing here trusts what it reads
# ---------------------------------------------------------------------------


def test_a_file_that_is_not_toml_is_a_note_and_not_an_exception():
    rules, notes = toml_io.loads("this is not toml {{{")
    assert rules == []
    assert len(notes) == 1
    assert "TOML" in notes[0]


def test_a_later_format_version_is_refused_rather_than_guessed_at():
    """
    A field this version knows may mean something else in the version that
    wrote it, and applying the old meaning to a colleague's rules silently is
    worse than declining to.
    """
    text = toml_io.dumps([a_rule()]).replace(
        "format_version = 1", f"format_version = {toml_io.FORMAT_VERSION + 1}")
    rules, notes = toml_io.loads(text)
    assert rules == []
    assert "later version" in notes[0]


def test_an_older_format_version_is_read():
    """Refusing the future is not a reason to refuse the past."""
    text = toml_io.dumps([a_rule()]).replace("format_version = 1",
                                             "format_version = 0")
    rules, notes = toml_io.loads(text)
    assert [r.name for r in rules] == ["timeouts"]
    assert notes == []


def test_a_file_with_no_rules_says_so():
    rules, notes = toml_io.loads("format_version = 1\n")
    assert rules == []
    assert notes == ["no rules in the file"]


def test_a_rule_table_that_is_not_a_table_is_reported():
    rules, notes = toml_io.loads('format_version = 1\nrule = "nonsense"\n')
    assert rules == []
    assert "list of [[rule]] tables" in notes[0]


def test_one_unreadable_rule_does_not_cost_the_others():
    """
    `Ruleset.rejected`'s posture, applied to a file: one bad regex in a
    colleague's set must not take the other forty-nine down with it.
    """
    text = ("format_version = 1\n"
            '[[rule]]\nname = "good"\npattern = "x"\n'
            '[[rule]]\nname = "bad"\npattern = "("\nis_regex = true\n'
            '[[rule]]\nname = "also good"\npattern = "y"\n')
    rules, notes = toml_io.loads(text)
    assert [r.name for r in rules] == ["good", "also good"]
    assert len(notes) == 1
    assert "bad" in notes[0]


def test_a_dropped_rule_names_itself_and_says_why():
    """
    The value of a defensive reader is the reason it gives. "1 rule was
    skipped" sends the reader back to the file with nothing to look for.
    """
    text = ("format_version = 1\n"
            '[[rule]]\nname = "unclosed"\npattern = "(oops"\n'
            "is_regex = true\n")
    _, notes = toml_io.loads(text)
    assert "unclosed" in notes[0]


def test_a_nameless_rule_is_dropped():
    """The name is the handle every edit takes, so a rule without one is unusable."""
    text = 'format_version = 1\n[[rule]]\npattern = "x"\n'
    rules, notes = toml_io.loads(text)
    assert rules == []
    assert "no name" in notes[0]


def test_a_duplicate_name_is_dropped_rather_than_shadowing():
    text = ("format_version = 1\n"
            '[[rule]]\nname = "dup"\npattern = "x"\n'
            '[[rule]]\nname = "dup"\npattern = "y"\n')
    rules, notes = toml_io.loads(text)
    assert [r.pattern for r in rules] == ["x"]
    assert "duplicate" in notes[0]


def test_an_integer_where_a_bool_belongs_is_refused_not_coerced():
    """
    A `1` here means a hand edit, and coercing it would be guessing at intent
    on a file we have just decided not to trust.
    """
    text = ('format_version = 1\n[[rule]]\nname = "n"\n'
            'pattern = "x"\nbold = 1\n')
    rules, notes = toml_io.loads(text)
    assert rules == []
    assert "true or false" in notes[0]


def test_an_unknown_severity_class_is_refused():
    text = ('format_version = 1\n[[rule]]\nname = "n"\n'
            'pattern = "x"\nseverity = "CATASTROPHE"\n')
    rules, notes = toml_io.loads(text)
    assert rules == []
    assert "eight classes" in notes[0]


def test_a_file_cannot_claim_a_rule_is_built_in():
    """
    `builtin` carries the protection SPEC 10.1 gives shipped rules -- never
    silently overwritten -- and a file someone sent must not be able to claim
    it. Not in the schema, so it is ignored like any unknown key.
    """
    text = ('format_version = 1\n[[rule]]\nname = "n"\n'
            'pattern = "x"\nbuiltin = true\n')
    rules, notes = toml_io.loads(text)
    assert notes == []
    assert rules[0].builtin is False


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------


def test_save_and_load_a_file(tmp_path):
    rule = a_rule(fg="#ff8800", priority=2)
    written = toml_io.save([rule], tmp_path / "rules.toml", name="Triage")
    assert written.name == "rules.toml"
    rules, notes = toml_io.load(written)
    assert notes == []
    assert rules == [rule]
    assert toml_io.name_of_file(written) == "Triage"


def test_save_adds_the_extension_when_there_is_none(tmp_path):
    written = toml_io.save([a_rule()], tmp_path / "rules")
    assert written.suffix == toml_io.SUFFIX
    assert written.exists()


def test_save_leaves_no_temporary_file_behind(tmp_path):
    """
    Written whole and moved into place, so an interrupted export leaves what
    was there before intact rather than half a file -- the likely target being
    a working copy someone is about to commit.
    """
    toml_io.save([a_rule()], tmp_path / "rules.toml")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rules.toml"]


def test_an_existing_file_is_replaced_whole(tmp_path):
    path = tmp_path / "rules.toml"
    toml_io.save([a_rule(name="first", pattern="a")], path)
    toml_io.save([a_rule(name="second", pattern="b")], path)
    rules, notes = toml_io.load(path)
    assert [r.name for r in rules] == ["second"]
    assert notes == []


def test_a_missing_file_is_a_note_and_not_an_exception(tmp_path):
    """Import is something a reader does by hand, so the wrong file is ordinary."""
    rules, notes = toml_io.load(tmp_path / "nope.toml")
    assert rules == []
    assert "nope.toml" in notes[0]


def test_a_file_that_is_not_utf8_is_a_note(tmp_path):
    path = tmp_path / "rules.toml"
    path.write_bytes(b'format_version = 1\n[[rule]]\nname = "\xff\xfe"\n')
    rules, notes = toml_io.load(path)
    assert rules == []
    assert "UTF-8" in notes[0]


def test_name_of_answers_for_a_file_whose_rules_are_all_rejected():
    """
    Used to label what was imported, so it has to answer for a bad file as
    well as a good one.
    """
    text = ('format_version = 1\nname = "Theirs"\n'
            '[[rule]]\npattern = "x"\n')
    assert toml_io.name_of(text) == "Theirs"
    assert toml_io.loads(text)[0] == []


def test_name_of_a_file_that_is_not_toml_is_empty_rather_than_an_error():
    assert toml_io.name_of("not toml {{{") == ""


# ---------------------------------------------------------------------------
# one schema, three stores
# ---------------------------------------------------------------------------


def test_the_registry_and_the_shared_file_agree_on_every_rule():
    """
    The reason this module converts rows rather than rules: three stores that
    each decided what a rule contains would drift, and the symptom would be a
    rule that survives a restart but not an export.
    """
    rules = [
        a_rule(name="a", fg="#fff", bold=True, severity=Severity.ERROR),
        a_rule(name="b", pattern=r"\d+", is_regex=True, scope="match",
               enabled=False, on_strips=True, priority=9),
    ]
    via_json, json_notes = store.load(store.dump(rules))
    via_toml, toml_notes = toml_io.loads(toml_io.dumps(rules))
    assert json_notes == [] and toml_notes == []
    assert via_json == via_toml == rules

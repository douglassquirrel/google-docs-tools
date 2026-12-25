"""set-paragraph against the stand-in: one paragraph made a block quote, or body text again, in the
house format's own terms, as a suggestion or outright, and every refusal."""
import json
import os
import subprocess
import sys

import pytest

from tests.conftest import FOOTNOTE, Para, view
from tests.tier1.test_doc_format import H2, QUOTE, QUOTED, SET_OFF, dim
from tests.tier2.conftest import DOC_ID
from tests.tier2.test_check_doc_format import WARNING

CHANGE = ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)
ACCEPTED = "PREVIEW_SUGGESTIONS_ACCEPTED"
LINES = ["Document: A draft for tests", "Paragraph: " + QUOTE]
INDENTS = "first-line indent 1 in, left indent 1 in, right indent 0.5 in"
BODY_INDENTS = "first-line indent 0.5 in, left indent 0 in, right indent 0 in"


def sent(fake):
    return [json.loads(c["body"].decode("utf-8")) for c in fake.calls
            if (c["method"], c["path"]) == CHANGE]


def styles(fake, mode="SUGGESTIONS_INLINE"):
    """Each paragraph's own indents, in a view mode."""
    return [spec.style if isinstance(spec, Para) else {}
            for spec in fake.structured(DOC_ID, mode)]


def test_help_names_the_flags_and_contacts_nothing(set_paragraph, fake):
    result = set_paragraph("--help", defaults=False)
    assert result.code == 0
    for word in ("DOC", "--words", "--as", "block_quote", "body", "--format", "--direct",
                 "--dry-run", "--timeout", "suggestion"):
        assert word in result.out
    assert fake.calls == []


def test_a_paragraph_is_suggested_as_a_block_quote_in_one_write(set_paragraph, fake):
    before = fake.paragraphs(DOC_ID)
    result = set_paragraph()
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == LINES + [
        "Set: " + INDENTS, "Suggested as a block quote; once accepted, the paragraph has the format."]
    assert fake.writes() == [CHANGE]
    (change,) = sent(fake)
    assert change["writeControl"] == {"requiredRevisionId": "revision-1", "writeMode": "SUGGEST"}
    assert change["requests"] == [{"updateParagraphStyle": {
        "range": {"startIndex": 12, "endIndex": 53},
        "paragraphStyle": {"indentFirstLine": dim(72), "indentStart": dim(72), "indentEnd": dim(36)},
        "fields": "indentFirstLine,indentStart,indentEnd"}}]
    assert styles(fake) == [{}, {}, {}]
    assert styles(fake, ACCEPTED)[1] == {
        "indentFirstLine": dim(72), "indentStart": dim(72), "indentEnd": dim(36)}
    assert fake.paragraphs(DOC_ID) == before
    assert fake.footnote(DOC_ID, "n-1") == [[(" A note.", {})]]
    assert [view(c) for c in fake.calls if c["path"] == "/v1/documents/" + DOC_ID] == [
        {}, {"suggestionsViewMode": [ACCEPTED]}]


def test_direct_sets_it_outright_and_the_check_then_passes_it(set_paragraph, doc_format, fake):
    set_paragraph.document()  # doc_format's fixture came after with no document of its own
    result = set_paragraph("--direct")
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines()[-1] == "Made a block quote; the paragraph has the format."
    assert sent(fake)[0]["writeControl"] == {"requiredRevisionId": "revision-1"}
    assert styles(fake)[1] == {"indentFirstLine": dim(72), "indentStart": dim(72),
                               "indentEnd": dim(36)}
    doc_format.file.write_text(json.dumps(QUOTED), encoding="utf-8")
    checked = doc_format()
    assert (checked.code, checked.out) == (0, "Format: everything matches.\n")
    assert len(fake.writes()) == 1


def test_a_block_quote_is_made_body_text_again(set_paragraph, fake):
    set_paragraph.document(["Body text.", Para(QUOTE, SET_OFF)])
    set_paragraph.format(dict(QUOTED, block_quote=dict(QUOTED["block_quote"], paragraphs=[])))
    result = set_paragraph("--as", "body", "--direct")
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == LINES + [
        "Set: " + BODY_INDENTS, "Made body text; the paragraph has the format."]
    assert styles(fake)[1] == {"indentFirstLine": dim(36), "indentStart": dim(0),
                               "indentEnd": dim(0)}


def test_a_paragraph_that_already_has_the_format_is_left(set_paragraph, fake):
    set_paragraph.document(["Body text.", Para(QUOTE, SET_OFF)])
    result = set_paragraph()
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == LINES + [
        "Already a block quote, as the format says; nothing changed."]
    assert fake.writes() == []


def test_dry_run_says_what_would_be_set_and_writes_nothing(set_paragraph, fake):
    for flags, last in ((["--dry-run"], ("Would be suggested as a block quote; nothing changed "
                         "(--dry-run).")),
                        (["--dry-run", "--direct"], ("Would be made a block quote; nothing changed "
                         "(--dry-run)."))):
        result = set_paragraph(*flags)
        assert (result.code, result.err) == (0, "")
        assert result.out.splitlines() == LINES + ["Would set: " + INDENTS, last]
    assert fake.writes() == []


def test_a_block_quote_the_format_does_not_list_is_said(set_paragraph):
    set_paragraph.format(dict(QUOTED, block_quote=dict(QUOTED["block_quote"], paragraphs=["It was o"])))
    result = set_paragraph("--direct")
    assert result.code == 0
    assert result.out.splitlines()[-1] == (
        "The format file does not list this paragraph's opening words under block_quote, so "
        "check-doc-format would take it for body text: add them.")


def test_body_text_the_format_still_lists_is_said(set_paragraph):
    set_paragraph.document(["Body text.", Para(QUOTE, SET_OFF)])
    result = set_paragraph("--as", "body", "--direct")
    assert result.code == 0
    assert result.out.splitlines()[-1] == (
        "The format file still lists this paragraph's opening words under block_quote, so "
        "check-doc-format would take it for a block quote: take them out.")


def test_words_that_do_not_say_one_body_paragraph_are_exit_5_and_nothing_is_written(
        set_paragraph, fake):
    for words, told in (("not there", '"not there" is not in the document.'),
                        ("text", '"text" is in the document 2 times'),
                        ("A heading", "is a heading 2: only body text and block quotes")):
        set_paragraph.document(["Body text.", "More text.", Para("A heading", H2)])
        result = set_paragraph("--words", words)
        assert (result.code, result.out) == (5, "")
        assert told in result.err
        assert result.err.endswith(" Nothing was changed.\n")
    assert fake.writes() == []


@pytest.mark.parametrize("fmt,argv,told", [
    ({"body": {"size": 12}}, [], "has no block_quote part"),
    ({"block_quote": {"size": 12}}, ["--as", "body"], "has no body part"),
    ({"block_quote": {"paragraphs": ["It was"]}}, [], "block_quote part sets nothing"),
    ({"body": {"size": 12, "left_indent_inches": 0},
      "block_quote": {"left_indent_inches": 0.5, "right_indent_inches": 0.5, "line_spacing": 1,
                      "paragraphs": []}}, ["--as", "body"],
     "body part does not say line_spacing, right_indent_inches, which its block_quote part sets"),
    ({"body": {"size": "12"}}, [], 'body: "size" must be a number above 0'),
])
def test_a_format_file_that_does_not_say_enough_is_exit_2_and_nothing_is_contacted(
        set_paragraph, fake, fmt, argv, told):
    set_paragraph.format(fmt)
    result = set_paragraph(*argv)
    assert (result.code, result.out) == (2, "")
    assert told in result.err
    assert fake.calls == []


@pytest.mark.parametrize("argv", [
    ["--words", " "], ["--words", "two\nlines"], ["--as", "heading_2"], ["--format", "/no/such"],
])
def test_bad_arguments_are_exit_2_and_nothing_is_contacted(set_paragraph, fake, argv):
    result = set_paragraph(*argv)
    assert result.code == 2
    assert fake.calls == []


def test_a_document_changed_while_it_was_read_is_left_alone(set_paragraph, fake):
    fake.edited_after_reading = True
    result = set_paragraph()
    assert result.code == 4
    assert "changed while set-paragraph was reading it, so nothing was changed" in result.err


def test_an_error_from_google_on_the_change_is_exit_4_and_nothing_changed(set_paragraph, fake):
    fake.answers[CHANGE] = (403, {"error": {"code": 403, "message": "Internal Error"}})
    result = set_paragraph()
    assert result.code == 4
    assert "Internal Error" in result.err and "nothing was changed" in result.err


def test_out_of_reach_while_changing_says_it_may_or_may_not_be_done(set_paragraph, fake):
    fake.unreachable_after = 3
    result = set_paragraph()
    assert result.code == 4
    assert "may or may not" in result.err


@pytest.mark.parametrize("after,step", [(0, "signing in"), (1, "looking up the document"),
                                        (2, "reading the document"), (4, "reading the document again")])
def test_google_out_of_reach_is_exit_4_naming_the_step(set_paragraph, fake, after, step):
    fake.unreachable_after = after
    result = set_paragraph()
    assert result.code == 4
    assert "could not be reached while " + step in result.err


def test_a_paragraph_without_the_format_afterwards_is_exit_5(set_paragraph, fake, monkeypatch):
    changed = fake._change

    def lost(entry, doc_id, body):
        characters = [[character, dict(style)] for character, style in entry["characters"]]
        answer = changed(entry, doc_id, body)
        entry["characters"] = characters
        return answer

    monkeypatch.setattr(fake, "_change", lost)
    result = set_paragraph()
    assert result.code == 5
    assert "does not have the format" in result.err and INDENTS in result.err


def test_text_that_is_not_what_it_was_afterwards_is_exit_5(set_paragraph, fake, monkeypatch):
    changed = fake._change

    def typed(entry, doc_id, body):
        answer = changed(entry, doc_id, body)
        at = next(n for n, (character, _) in enumerate(entry["characters"]) if character == FOOTNOTE)
        del entry["characters"][at]
        return answer

    monkeypatch.setattr(fake, "_change", typed)
    result = set_paragraph()
    assert result.code == 5
    assert "text or footnote marks are not what they were" in result.err


def test_a_paragraph_gone_afterwards_is_exit_5(set_paragraph, fake, monkeypatch):
    changed = fake._change

    def gone(entry, doc_id, body):
        answer = changed(entry, doc_id, body)
        entry["characters"] = entry["characters"][:11]
        return answer

    monkeypatch.setattr(fake, "_change", gone)
    result = set_paragraph()
    assert result.code == 5
    assert "cannot be found again" in result.err


def test_a_bad_id_or_a_missing_secret_is_refused(set_paragraph, fake, env):
    assert set_paragraph("no id!", "--words", "x", "--as", "body", "--format", "f",
                         defaults=False).code == 2
    result = set_paragraph(environment={"GOOGLE_OAUTH_CLIENT_ID": "x"})
    assert result.code == 3
    assert fake.calls == []


def test_a_document_in_the_bin_is_exit_5(set_paragraph, fake):
    fake.files[DOC_ID]["trashed"] = True
    assert set_paragraph().code == 5


def test_hostile_words_are_only_words(set_paragraph, fake):
    hostile = "it's a \\ \"test\" $HOME `id` </script> é 🐿️"
    set_paragraph.document(["Body text.", hostile])
    result = set_paragraph("--words", hostile, "--direct")
    assert (result.code, result.err) == (0, "")
    assert styles(fake)[1]["indentStart"] == dim(72)


def test_the_command_runs_from_any_folder(tmp_path):
    checkout = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ran = subprocess.run([sys.executable, os.path.join(checkout, "set-paragraph"), "--help"],
                         cwd=tmp_path, capture_output=True, text=True, check=False)
    assert ran.returncode == 0 and "usage: set-paragraph" in ran.stdout


def test_an_error_from_google_on_reading_is_exit_4_with_its_words(set_paragraph, fake):
    fake.answers[("GET", "/v1/documents/" + DOC_ID)] = (
        500, {"error": {"code": 500, "message": "Internal Error"}})
    result = set_paragraph()
    assert result.code == 4
    assert "while reading the document: " in result.err and "Internal Error" in result.err


# beyond-ai's Request 18.
@pytest.mark.parametrize("first,warned", [(0, True), (0.5, False), (0.75, False)])
def test_a_block_quote_whose_first_line_would_hang_is_set_and_warned_of(
        set_paragraph, fake, first, warned):
    set_paragraph.format(dict(QUOTED, block_quote=dict(
        QUOTED["block_quote"], first_line_indent_inches=first, left_indent_inches=0.5)))
    for flags in (["--dry-run"], ["--direct"]):
        result = set_paragraph(*flags)
        assert (result.code, result.err) == (0, "")
        assert (WARNING in result.out.splitlines()) is warned
        assert ("Warning" in result.out) is warned
    assert styles(fake, ACCEPTED)[1]["indentStart"] == dim(36)


def test_body_text_is_not_warned_of_a_hanging_block_quote(set_paragraph):
    set_paragraph.document(["Body text.", Para(QUOTE, SET_OFF)])
    set_paragraph.format(dict(QUOTED, block_quote=dict(
        QUOTED["block_quote"], first_line_indent_inches=0, left_indent_inches=0.5, paragraphs=[])))
    result = set_paragraph("--as", "body", "--direct")
    assert (result.code, "Warning" in result.out) == (0, False)


def test_a_page_break_the_part_says_is_off_is_taken_off_with_the_rest(set_paragraph, fake):
    set_paragraph.document(["Body text.", Para(QUOTE, dict(SET_OFF, pageBreakBefore=True))])
    set_paragraph.format(dict(QUOTED, block_quote=dict(QUOTED["block_quote"],
                                                       page_break_before=False)))
    result = set_paragraph("--direct")
    assert (result.code, result.err) == (0, "")
    assert "Set: page break before off" in result.out
    assert styles(fake)[1]["pageBreakBefore"] is False

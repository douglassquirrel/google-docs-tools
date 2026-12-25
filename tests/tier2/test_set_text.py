"""set-text against the stand-in: given words underlined, or plain again, as suggestions or outright,
and every refusal."""
import json
import os
import subprocess
import sys

import pytest

from tests.conftest import FOOTNOTE, RELOOKED, Para, view
from tests.tier1.test_doc_format import QUOTE, QUOTED, SET_OFF
from tests.tier2.conftest import DOC_ID

CHANGE = ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)
ACCEPTED = "PREVIEW_SUGGESTIONS_ACCEPTED"
U = {"underline": True}
LINES = ["U1 | …first paragraph, with [a common pair]. |",
         "phrase 2 | It was a [long quotation], invented here. |"]


def sent(fake):
    return [json.loads(c["body"].decode("utf-8")) for c in fake.calls
            if (c["method"], c["path"]) == CHANGE]


def underlined(fake, mode=ACCEPTED):
    """Each paragraph's underlined words, in a view mode."""
    return [[text for text, style in runs if style.get("underline")]
            for runs in fake.paragraphs(DOC_ID, mode)]


def plain(fake, mode=ACCEPTED):
    """The document's text, its footnote marks shown, in a view mode."""
    return ["".join(text for text, _ in runs) for runs in fake.paragraphs(DOC_ID, mode)]


def test_help_names_the_flags_and_contacts_nothing(set_text, fake):
    result = set_text("--help", defaults=False)
    assert result.code == 0
    for word in ("DOC", "LIST", "--as", "underline", "plain", "--direct", "--dry-run", "--timeout",
                 "suggestion", '"in"', '"occurrence"'):
        assert word in result.out
    assert fake.calls == []


def test_phrases_are_suggested_underlined_in_one_write_and_nothing_else_changes(set_text, fake):
    before = plain(fake)
    result = set_text()
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == [line + " suggested" for line in LINES] + [
        "2 phrases suggested as underlined; each is so once accepted."]
    assert fake.writes() == [CHANGE]
    (change,) = sent(fake)
    assert change["writeControl"] == {"requiredRevisionId": "revision-1", "writeMode": "SUGGEST"}
    assert [request["updateTextStyle"]["fields"] for request in change["requests"]] == [
        "underline", "underline"]
    assert underlined(fake, "SUGGESTIONS_INLINE") == [[], [], []]
    assert underlined(fake) == [["a common pair"], ["long quotation"], []]
    assert plain(fake) == before
    assert fake.footnote(DOC_ID, "n-1") == [[(" A note.", {})]]
    assert [view(c) for c in fake.calls if c["path"] == "/v1/documents/" + DOC_ID] == [
        {}, {"suggestionsViewMode": [ACCEPTED]}]


def test_direct_underlines_outright_and_the_look_is_otherwise_kept(set_text, doc_format, fake):
    set_text.document([[("A ", {}), ("bold", {"bold": True}), (" phrase here", {"italic": True})]])
    set_text.list([{"find": "bold phrase"}])
    result = set_text("--direct")
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines()[-1] == "1 phrase made underlined; each is so."
    assert "writeMode" not in sent(fake)[0]["writeControl"]
    assert fake.paragraphs(DOC_ID, "SUGGESTIONS_INLINE") == [[
        ("A ", {}), ("bold", {"bold": True, "underline": True}),
        (" phrase", {"italic": True, "underline": True}), (" here", {"italic": True})]]


def test_the_house_format_still_passes_an_underlined_block_quote(set_text, doc_format, fake):
    quote = [(QUOTE, {}), (FOOTNOTE, {"footnote": "n-1"})]
    doc_format.document(["Body text.", Para(quote, SET_OFF)])
    doc_format.file.write_text(json.dumps(QUOTED), encoding="utf-8")
    set_text.list([{"find": "long quotation"}])
    assert set_text("--direct").code == 0
    checked = doc_format()
    assert (checked.code, checked.out) == (0, "Format: everything matches.\n")


def test_plain_takes_the_underline_off_again(set_text, fake):
    assert set_text("--direct").code == 0
    result = set_text("--as", "plain", "--direct")
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == [line + " made plain" for line in LINES] + [
        "2 phrases made plain; each is so."]
    assert underlined(fake, "SUGGESTIONS_INLINE") == [[], [], []]


def test_plain_is_suggested_too(set_text, fake):
    set_text.document([[("a ", {}), ("phrase", U)]])
    set_text.list([{"find": "phrase"}])
    result = set_text("--as", "plain")
    assert result.out.splitlines()[-1] == "1 phrase suggested as plain; each is so once accepted."
    assert (underlined(fake, "SUGGESTIONS_INLINE"), underlined(fake)) == ([["phrase"]], [[]])


def test_phrases_already_so_are_left_and_said(set_text, fake):
    set_text.document([[("a ", {}), ("phrase", U), (" and another", {})]])
    set_text.list([{"find": "phrase"}])
    result = set_text()
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == ["phrase 1 | a [phrase] and another | already underlined",
                                       "Every phrase is already underlined; nothing changed."]
    assert fake.writes() == []
    set_text.list([{"find": "phrase"}, {"find": "another"}])
    result = set_text("--direct")
    assert result.out.splitlines() == [
        "phrase 1 | a [phrase] and another | already underlined",
        "phrase 2 | a phrase and [another] | made underlined",
        "1 phrase made underlined, 1 already so; each is so."]
    assert len(sent(fake)[0]["requests"]) == 1


def test_dry_run_says_what_would_be_done_and_writes_nothing(set_text, fake):
    for flags, done in (([], "suggested"), (["--direct"], "made underlined")):
        result = set_text("--dry-run", *flags)
        assert (result.code, result.err) == (0, "")
        assert result.out.splitlines() == ["%s would be %s" % (line, done) for line in LINES] + [
            "2 phrases checked; nothing changed (--dry-run)."]
    assert fake.writes() == []


def test_a_phrase_that_cannot_be_set_is_exit_5_naming_every_fault_and_nothing_is_changed(
        set_text, fake):
    set_text.list([{"find": "long quotation"}, {"find": "not there"},
                   {"id": "U3", "find": "a common pair", "in": "nowhere"}])
    result = set_text()
    assert (result.code, result.out) == (5, "")
    assert result.err == (
        "set-text: 2 of the 3 phrases cannot be set, so nothing was changed:\n"
        '  phrase 2: "not there" is not in the document (a phrase cannot run across a paragraph '
        "break, a footnote mark, a chip or a picture)\n"
        '  U3: no paragraph holds "nowhere"\n')
    assert fake.writes() == []


def test_a_phrase_with_a_suggested_underline_is_refused_until_it_is_accepted(set_text, fake):
    assert set_text().code == 0
    result = set_text("--as", "plain")
    assert result.code == 5
    assert result.err.count("has a suggested underline already") == 2
    assert len(fake.writes()) == 1


def test_a_bad_list_is_exit_2_naming_its_faults_and_nothing_is_contacted(set_text, fake):
    set_text.list([{"find": ""}, {"find": "a", "replace": "b"}])
    result = set_text()
    assert (result.code, result.out) == (2, "")
    assert result.err.splitlines()[1:] == ['  phrase 1: "find" must be text and not empty',
                                           '  phrase 2: unknown key "replace"']
    assert fake.calls == []


def test_a_list_that_cannot_be_read_is_exit_2(set_text, fake):
    set_text.file.write_bytes(b"\xff\xfe[")
    assert "not text in UTF-8" in set_text().err
    set_text.file.unlink()
    result = set_text()
    assert result.code == 2 and "could not be read" in result.err
    assert fake.calls == []


@pytest.mark.parametrize("argv", [["--as", "bold"], ["--timeout", "0"], ["--no-such-flag"]])
def test_bad_arguments_are_exit_2_and_nothing_is_contacted(set_text, fake, argv):
    assert set_text(*argv).code == 2
    assert fake.calls == []


def test_the_look_must_be_named(set_text, fake):
    assert set_text(DOC_ID, str(set_text.file), defaults=False).code == 2
    assert fake.calls == []


def test_a_document_changed_while_it_was_read_is_left_alone(set_text, fake):
    fake.edited_after_reading = True
    result = set_text()
    assert result.code == 4
    assert "changed while set-text was reading it, so nothing was changed" in result.err


def test_an_error_from_google_on_the_change_is_exit_4_and_nothing_changed(set_text, fake):
    fake.answers[CHANGE] = (403, {"error": {"code": 403, "message": "Internal Error"}})
    result = set_text()
    assert result.code == 4
    assert "Internal Error" in result.err and "nothing was changed" in result.err


@pytest.mark.parametrize("after,told", [
    (0, "could not be reached while signing in"),
    (1, "could not be reached while looking up the document"),
    (2, "could not be reached while reading the document"),
    (3, "may or may not have been set"),
    (4, "could not be reached while reading the document again")])
def test_google_out_of_reach_is_exit_4_naming_the_step(set_text, fake, after, told):
    fake.unreachable_after = after
    result = set_text()
    assert result.code == 4
    assert told in result.err


def test_an_error_from_google_on_reading_is_exit_4_with_its_words(set_text, fake):
    fake.answers[("GET", "/v1/documents/" + DOC_ID)] = (
        500, {"error": {"code": 500, "message": "Internal Error"}})
    result = set_text()
    assert result.code == 4
    assert "while reading the document: " in result.err and "Internal Error" in result.err


def test_a_phrase_not_so_afterwards_is_exit_5_and_marked(set_text, fake, monkeypatch):
    changed = fake._change

    def lost(entry, doc_id, body):
        answer = changed(entry, doc_id, body)
        for _, style in entry["characters"][:40]:
            style.pop(RELOOKED, None)
        return answer

    monkeypatch.setattr(fake, "_change", lost)
    result = set_text()
    assert result.code == 5
    assert result.out.splitlines() == [LINES[0] + " suggested, but NOT so in the document afterwards",
                                       LINES[1] + " suggested"]
    assert "1 of the 2 phrases is not as expected" in result.err


def test_a_missing_secret_is_exit_3_and_a_document_in_the_bin_exit_5(set_text, fake):
    assert set_text(environment={"GOOGLE_OAUTH_CLIENT_ID": "x"}).code == 3
    assert fake.calls == []
    fake.files[DOC_ID]["trashed"] = True
    assert set_text().code == 5


def test_hostile_words_are_only_words(set_text, fake):
    hostile = "it's a \\ \"test\" $HOME `id` </script> é 🐿️"
    set_text.document(["before " + hostile + " after"])
    set_text.list([{"find": hostile}])
    result = set_text("--direct")
    assert (result.code, result.err) == (0, "")
    assert underlined(fake) == [[hostile]]


def test_the_command_runs_from_any_folder(tmp_path):
    checkout = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ran = subprocess.run([sys.executable, os.path.join(checkout, "set-text"), "--help"],
                         cwd=tmp_path, capture_output=True, text=True, check=False)
    assert ran.returncode == 0 and "usage: set-text" in ran.stdout

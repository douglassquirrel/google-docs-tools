"""check-doc-format against the stand-in: a document checked against a house format and fixed."""
import json
import os
import subprocess
import sys

import pytest

from tests.conftest import FOOTNOTE, Para
from tests.tier1.test_doc_format import (
    BROKEN,
    H2,
    H3,
    LISTED,
    NO_BREAKS,
    PAGE,
    QUOTE,
    QUOTED,
    SET_OFF,
    dim,
)
from tests.tier2.conftest import DOC_ID

CHANGE = ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)
ARIAL = {"weightedFontFamily": {"fontFamily": "Arial"}, "fontSize": dim(11)}


def book():
    """An invented chapter in the house format, but for a pasted paragraph and a list item."""
    return [
        Para("Chapter 1: The start", H2),
        "Body text in the house format.",
        Para([("Pasted from the web.", ARIAL)], {"lineSpacing": 100}),
        Para("An indented item.", {"indentFirstLine": dim(18)}, {"listId": "list-1"}),
        Para("A section", H3),
        [("More text with ", {}), ("emphasis", {"italic": True}), (".", {})],
    ]


def texts(fake):
    return ["".join(text for text, _ in runs) for runs in fake.paragraphs(DOC_ID)]


REPORT = (
    "body text: font not Times New Roman: 1 paragraph\n"
    '  under "## Chapter 1: The start": Pasted from the web.\n'
    "body text: size not 12 pt: 1 paragraph\n"
    '  under "## Chapter 1: The start": Pasted from the web.\n'
    "body text: line spacing not 2: 1 paragraph\n"
    '  under "## Chapter 1: The start": Pasted from the web.\n'
    "list items: first-line indent not 0 in: 1 paragraph\n"
    '  under "## Chapter 1: The start": An indented item.\n'
    "Format: 4 problems in 2 paragraphs.\n")


def test_help_names_the_flags_and_contacts_nothing(doc_format, fake):
    result = doc_format("--help", defaults=False)
    assert result.code == 0
    for word in ("DOC", "--format", "--fix", "--dry-run", "-v", "--timeout", "never"):
        assert word in result.out
    assert fake.calls == []


def test_the_check_reports_what_does_not_match_exit_1_and_writes_nothing(doc_format, fake):
    doc_format.document(book())
    result = doc_format()
    assert (result.code, result.err, result.out) == (1, "", REPORT)
    assert fake.writes() == []


def test_a_document_in_the_format_is_exit_0(doc_format):
    doc_format.document([Para("Chapter 1: The start", H2), "Body text.",
                         Para("An item.", LISTED, {"listId": "list-1"})])
    result = doc_format()
    assert (result.code, result.out) == (0, "Format: everything matches.\n")


def test_verbose_shows_every_paragraph(doc_format):
    doc_format.document([Para("Chapter 1: Start", H2)] + [
        Para([("Pasted %d." % n, {"weightedFontFamily": {"fontFamily": "Arial"}})])
        for n in range(5)])
    assert "-v shows them all" in doc_format().out
    result = doc_format("-v")
    assert result.out.count("Pasted") == 5 and "-v shows" not in result.out


def test_fix_sets_the_format_checks_again_and_changes_no_text(doc_format, fake):
    doc_format.document(book(), dict(PAGE, marginLeft=dim(90)))
    before = texts(fake)
    result = doc_format("--fix")
    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "page: margins not 1 in\n" + REPORT.replace(
            "Format: 4 problems in 2 paragraphs.", "Format: 5 problems in 2 paragraphs and the page.")
        + "Set:\n"
        "  the page: margins 1 in\n"
        '  under "## Chapter 1: The start": Pasted from the web.: font Times New Roman, '
        "size 12 pt, line spacing 2\n"
        '  under "## Chapter 1: The start": An indented item.: first-line indent 0 in\n'
        "After the fix:\n"
        "Format: everything matches.\n")
    assert fake.writes() == [CHANGE]
    change = json.loads(fake.calls[[ (c["method"], c["path"]) for c in fake.calls].index(
        CHANGE)]["body"].decode("utf-8"))
    assert change["writeControl"] == {"requiredRevisionId": "revision-1"}
    assert texts(fake) == before
    assert fake.paragraphs(DOC_ID)[5] == [("More text with ", {}), ("emphasis", {"italic": True}),
                                          (".", {})]
    assert fake.files[DOC_ID]["documentStyle"]["marginLeft"] == dim(72)


def test_fix_leaves_what_it_must_not_fix_and_says_so_with_exit_1(doc_format, fake):
    doc_format.document([Para("The start", H2), [("Looks Like A Heading", {"bold": True})]])
    result = doc_format("--fix")
    assert result.code == 1
    assert result.out == (
        "heading 2: does not match ^Chapter \\d+: : 1 paragraph\n"
        "  at the start: The start\n"
        "body text: looks like a heading: 1 paragraph\n"
        '  under "## The start": Looks Like A Heading\n'
        "Format: 2 problems in 2 paragraphs.\n"
        "Nothing to set: what does not match is for a person to change.\n")
    assert fake.writes() == []


def test_fix_with_dry_run_says_what_it_would_set_and_writes_nothing(doc_format, fake):
    doc_format.document(book())
    result = doc_format("--fix", "--dry-run")
    assert result.code == 1
    assert result.out == REPORT + (
        "Would set:\n"
        '  under "## Chapter 1: The start": Pasted from the web.: font Times New Roman, '
        "size 12 pt, line spacing 2\n"
        '  under "## Chapter 1: The start": An indented item.: first-line indent 0 in\n'
        "Nothing changed (--dry-run).\n")
    assert fake.writes() == []


def test_a_document_changed_while_it_was_read_is_left_alone(doc_format, fake):
    doc_format.document(book())
    fake.edited_after_reading, fake.edits_left = True, 1
    result = doc_format("--fix")
    assert result.code == 4 and "changed" in result.err and "again" in result.err
    assert fake.paragraphs(DOC_ID)[2] == [("Pasted from the web.", ARIAL)]


def test_an_error_from_google_on_the_change_is_exit_4_and_nothing_changed(doc_format, fake):
    doc_format.document(book())
    fake.answers[CHANGE] = (500, {"error": {"code": 500, "message": "Backend Error"}})
    result = doc_format("--fix")
    assert result.code == 4 and "Backend Error" in result.err and "nothing was changed" in (
        result.err)


def test_out_of_reach_while_changing_says_it_may_or_may_not_be_done(doc_format, fake):
    doc_format.document(book())
    fake.unreachable_after = 3
    result = doc_format("--fix")
    assert result.code == 4 and "may or may not" in result.err


@pytest.mark.parametrize("content,told", [
    (b"{", "not JSON"),
    (b'{"body": {"font": 12}}', '"font" must be the name of a font'),
    (b"\xff not text", "UTF-8"),
])
def test_a_bad_format_file_is_exit_2_naming_its_faults_and_nothing_is_contacted(
        doc_format, fake, content, told):
    doc_format.file.write_bytes(content)
    result = doc_format()
    assert result.code == 2 and told in result.err and "house format.json" in result.err
    assert fake.calls == []


def test_a_format_file_that_is_not_there_or_not_named_is_exit_2(doc_format, fake):
    doc_format.file.unlink()
    assert doc_format().code == 2
    result = doc_format(DOC_ID, defaults=False)
    assert result.code == 2 and "--format" in result.err and fake.calls == []


@pytest.mark.parametrize("argv,code,told", [
    (("not an id",), 2, "document id"),
    (("no-such-document-at-all",), 5, "no-such-document-at-all"),
])
def test_a_bad_id_or_an_unknown_document_is_refused(doc_format, argv, code, told):
    doc_format.document(book())
    result = doc_format(*(argv + ("--format", str(doc_format.file))), defaults=False)
    assert result.code == code and told in result.err and result.out == ""


def test_a_missing_secret_is_exit_3_and_nothing_is_contacted(doc_format, fake, env):
    doc_format.document(book())
    environment = dict(env)
    del environment["GOOGLE_OAUTH_CLIENT_ID"]
    result = doc_format(environment=environment)
    assert result.code == 3 and fake.calls == []


@pytest.mark.parametrize("after,step", [
    (0, "signing in"), (1, "looking up the document"), (2, "reading the document"),
    (4, "reading the document again")])
def test_google_out_of_reach_is_exit_4_naming_the_step(doc_format, fake, after, step):
    doc_format.document(book())
    fake.unreachable_after = after
    result = doc_format("--fix")
    assert result.code == 4 and step in result.err


def test_the_command_runs_from_any_folder(tmp_path):
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    done = subprocess.run(
        [sys.executable, os.path.join(here, "check-doc-format"), "--help"],
        cwd=str(tmp_path), capture_output=True, text=True, env={"PATH": os.environ["PATH"]},
        check=False,
    )
    assert done.returncode == 0 and "--fix" in done.stdout and done.stderr == ""


def test_an_error_from_google_on_reading_is_exit_4_with_its_words(doc_format, fake):
    doc_format.document(book())
    fake.answers[("GET", "/v1/documents/%s" % DOC_ID)] = (
        500, {"error": {"code": 500, "message": "Backend Error"}})
    result = doc_format()
    assert result.code == 4 and "reading the document" in result.err and "Backend Error" in (
        result.err)


def test_fix_from_the_first_chapter_leaves_the_front_matter_and_empty_paragraphs_alone(
        doc_format, fake):
    from tests.tier1.test_doc_format import FORMAT, TITLE_PAGE

    doc_format.file.write_text(json.dumps(dict(FORMAT, start_at="heading_2")), encoding="utf-8")
    doc_format.document(TITLE_PAGE + [
        Para("Chapter 1: The start", H2), Para("", {"indentFirstLine": dim(0)}),
        Para("Chapter 2: The middle", H2), "Body text.",
        Para([("Pasted from the web.", ARIAL)])])
    before = fake.structured(DOC_ID)[:6]
    result = doc_format("--fix")
    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "body text: font not Times New Roman: 1 paragraph\n"
        '  under "## Chapter 2: The middle": Pasted from the web.\n'
        "body text: size not 12 pt: 1 paragraph\n"
        '  under "## Chapter 2: The middle": Pasted from the web.\n'
        "Left out: 4 paragraphs before the first heading 2.\n"
        "Format: 2 problems in 1 paragraph.\n"
        "Set:\n"
        '  under "## Chapter 2: The middle": Pasted from the web.: font Times New Roman, '
        "size 12 pt\n"
        "After the fix:\n"
        "Left out: 4 paragraphs before the first heading 2.\n"
        "Format: everything matches.\n")
    after = fake.structured(DOC_ID)
    assert [(p.runs, p.style) if isinstance(p, Para) else p for p in after[:6]] == [
        (p.runs, p.style) if isinstance(p, Para) else p for p in before]


def test_one_fix_that_sets_the_font_keeps_each_pieces_own_bold(doc_format, fake):
    # beyond-ai's Request 07: Google drops a piece's own bold when its font is set (seen
    # 22 November 2026), so a heading lost its bold until a second run, and a body line for good.
    arial = {"weightedFontFamily": {"fontFamily": "Arial"}}
    bold = dict(arial, bold=True)
    doc_format.document([
        Para([("A heading", bold)], H3),
        Para([("A bold label", bold)]),
        Para([("Some ", arial), ("strong", bold), (" words in a sentence long enough.", arial)]),
    ])
    result = doc_format("--fix")
    assert result.code == 1
    assert result.out.endswith("After the fix:\nbody text: looks like a heading: 1 paragraph\n"
                               '  under "### A heading": A bold label\n'
                               "Format: 1 problem in 1 paragraph.\n")
    times = {"weightedFontFamily": {"fontFamily": "Times New Roman", "weight": 400}}
    assert fake.paragraphs(DOC_ID) == [
        [("A heading", dict(times, bold=True))],
        [("A bold label", dict(times, bold=True))],
        [("Some ", times), ("strong", dict(times, bold=True)),
         (" words in a sentence long enough.", times)]]
    again = doc_format()
    assert again.out.splitlines()[-1] == "Format: 1 problem in 1 paragraph."


# beyond-ai's Request 09: footnotes in the body's font, smaller.
TIMES_10 = {"weightedFontFamily": {"fontFamily": "Times New Roman"}, "fontSize": dim(10)}
ARIAL_10 = {"weightedFontFamily": {"fontFamily": "Arial"}, "fontSize": dim(10)}
FOOTNOTE_REPORT = (
    "footnote: font not Times New Roman: 2 paragraphs\n"
    "  footnote 1: Jo Bloggs, A Made-Up Book, p. 3.\n"
    "  footnote 2: A note made by hand, in bold.\n"
    "footnote: size not 10 pt: 1 paragraph\n"
    "  footnote 2: A note made by hand, in bold.\n"
    "Format: 3 problems in 2 paragraphs.\n")


def with_footnotes(doc_format, fake):
    doc_format.file.write_text(json.dumps({
        "body": {"font": "Times New Roman", "size": 12},
        "footnote": {"font": "Times New Roman", "size": 10}}), encoding="utf-8")
    fake.add_document(DOC_ID, "A draft for tests", ["root"], [
        [("A quoted line", TIMES_12), (FOOTNOTE, {"footnote": "n-1"}), (" ends here.", TIMES_12)],
        [("Another line", TIMES_12), (FOOTNOTE, {"footnote": "n-2"}), (".", TIMES_12)],
    ], footnotes={
        "n-1": [("Jo Bloggs, ", ARIAL_10), ("A Made-Up Book", dict(ARIAL_10, italic=True)),
                (", p. 3.", ARIAL_10)],
        "n-2": [("A note made by hand, ", ARIAL_11), ("in bold", dict(ARIAL_11, bold=True)),
                (".", ARIAL_11)]})
    fake.files[DOC_ID]["footnotes"]["n-1"][0][1] = dict(ARIAL_10)  # Google's space, in its look
    fake.files[DOC_ID]["footnotes"]["n-2"][0][1] = dict(ARIAL_11)


TIMES_12 = {"weightedFontFamily": {"fontFamily": "Times New Roman"}, "fontSize": dim(12)}
ARIAL_11 = {"weightedFontFamily": {"fontFamily": "Arial"}, "fontSize": dim(11)}


def test_the_check_reports_footnotes_not_in_the_format_and_writes_nothing(doc_format, fake):
    with_footnotes(doc_format, fake)
    result = doc_format()
    assert (result.code, result.err) == (1, "")
    assert result.out == FOOTNOTE_REPORT
    assert fake.writes() == []


def test_fix_dry_run_says_what_it_would_set_in_each_footnote(doc_format, fake):
    with_footnotes(doc_format, fake)
    result = doc_format("--fix", "--dry-run")
    assert result.code == 1
    assert result.out == FOOTNOTE_REPORT + (
        "Would set:\n"
        "  footnote 1: Jo Bloggs, A Made-Up Book, p. 3.: font Times New Roman\n"
        "  footnote 2: A note made by hand, in bold.: font Times New Roman, size 10 pt\n"
        "Nothing changed (--dry-run).\n")
    assert fake.writes() == []


def test_fix_sets_each_footnote_keeping_italic_and_bold_and_checks_again(doc_format, fake):
    with_footnotes(doc_format, fake)
    body = fake.paragraphs(DOC_ID)
    result = doc_format("--fix")
    assert (result.code, result.err) == (0, "")
    assert result.out.endswith("After the fix:\nFormat: everything matches.\n")
    assert fake.writes() == [CHANGE]
    times = {"weightedFontFamily": {"fontFamily": "Times New Roman", "weight": 400},
             "fontSize": dim(10)}
    assert fake.footnote(DOC_ID, "n-1") == [[(" Jo Bloggs, ", times),
                                             ("A Made-Up Book", dict(times, italic=True)),
                                             (", p. 3.", times)]]
    assert fake.footnote(DOC_ID, "n-2") == [[(" A note made by hand, ", times),
                                             ("in bold", dict(times, bold=True)), (".", times)]]
    assert fake.paragraphs(DOC_ID) == body
    assert doc_format().out == "Format: everything matches.\n"


def test_fix_sets_a_left_indent_but_leaves_a_tabbed_paragraphs_first_line_and_its_tab(
        doc_format, fake):
    # beyond-ai's Request 10: three paragraphs typed with a tab went to about 1 in after --fix.
    doc_format.file.write_text(json.dumps({"body": {"first_line_indent_inches": 0.5,
                                                    "left_indent_inches": 0}}), encoding="utf-8")
    doc_format.document([
        Para("\tTyped new, with a tab.", {"indentFirstLine": dim(0)}),
        Para("A block indented by hand.", {"indentStart": dim(36)}),
    ])
    result = doc_format("--fix")
    assert result.code == 1
    assert result.out == (
        "body text: first-line indent not 0.5 in: 1 paragraph\n"
        "  at the start: Typed new, with a tab.\n"
        "body text: starts with a tab: take it out, the first-line indent does that: 1 paragraph\n"
        "  at the start: Typed new, with a tab.\n"
        "body text: left indent not 0 in: 1 paragraph\n"
        '  after "Typed new, with a tab.": A block indented by hand.\n'
        "Format: 3 problems in 2 paragraphs.\n"
        "Set:\n"
        '  after "Typed new, with a tab.": A block indented by hand.: left indent 0 in\n'
        "After the fix:\n"
        "body text: first-line indent not 0.5 in: 1 paragraph\n"
        "  at the start: Typed new, with a tab.\n"
        "body text: starts with a tab: take it out, the first-line indent does that: 1 paragraph\n"
        "  at the start: Typed new, with a tab.\n"
        "Format: 2 problems in 1 paragraph.\n")
    assert [style.get("paragraph") for character, style in fake.files[DOC_ID]["characters"]
            if character == "\n"] == [{"indentFirstLine": dim(0)},
                                      {"indentStart": {"magnitude": 0, "unit": "PT"}}]
    assert fake.paragraphs(DOC_ID)[0] == [("\tTyped new, with a tab.", {})]


# beyond-ai's Request 17: block quotes.
def quoting(doc_format, paragraphs):
    doc_format.file.write_text(json.dumps(QUOTED), encoding="utf-8")
    doc_format.document(paragraphs)


def test_fix_sets_a_listed_block_quote_and_leaves_one_already_set(doc_format, fake):
    quoting(doc_format, ["Body text.", QUOTE])
    result = doc_format("--fix")
    assert result.code == 0, result.out + result.err
    assert result.out.splitlines()[-4:] == [
        "Set:",
        ('  after "Body text.": It was a long quotation, invented here.: first-line indent 1 in, '
         "left indent 1 in, right indent 0.5 in"),
        "After the fix:", "Format: everything matches."]
    before = fake.files[DOC_ID]["characters"]
    assert doc_format("--fix").code == 0
    assert fake.files[DOC_ID]["characters"] == before
    assert fake.writes() == [CHANGE]


def test_fix_makes_body_text_again_of_a_block_quote_no_longer_listed(doc_format, fake):
    quoting(doc_format, ["Body text.", Para(QUOTE, SET_OFF)])
    doc_format.file.write_text(json.dumps(dict(QUOTED, block_quote=dict(
        QUOTED["block_quote"], paragraphs=[]))), encoding="utf-8")
    result = doc_format("--fix")
    assert result.code == 0, result.out + result.err
    assert texts(fake) == ["Body text.", QUOTE]
    (style,) = [end["paragraph"] for character, end in fake.files[DOC_ID]["characters"]
                if character == "\n" and "paragraph" in end]
    assert style == {"indentFirstLine": dim(36), "indentStart": dim(0), "indentEnd": dim(0)}


@pytest.mark.parametrize("paragraphs,fault", [
    (["Body text, " + QUOTE], 'no paragraph starts "It was a long"'),
    ([QUOTE, "It was a long time."], '2 paragraphs start "It was a long"; give more of its words'),
])
def test_fix_changes_nothing_when_opening_words_do_not_start_one_paragraph(
        doc_format, fake, paragraphs, fault):
    quoting(doc_format, paragraphs + [Para("Pasted text.", {"lineSpacing": 100})])
    for flags in (["--fix"], ["--fix", "--dry-run"]):
        result = doc_format(*flags)
        assert result.code == 5
        assert "block quote: " + fault in result.out
        assert result.err == (
            "check-doc-format: nothing was changed: a block quote that cannot be told from body "
            "text might be set as body text. Put the format file's opening words right (%s), and "
            "run it again.\n" % fault)
    assert fake.writes() == []


def test_the_check_of_unsure_opening_words_is_exit_1(doc_format, fake):
    quoting(doc_format, ["Body text."])
    result = doc_format()
    assert (result.code, result.err) == (1, "")
    assert 'block quote: no paragraph starts "It was a long"' in result.out


# beyond-ai's Request 18.
HANGING = dict(QUOTED, block_quote=dict(QUOTED["block_quote"], first_line_indent_inches=0,
                                        left_indent_inches=0.5))
HUNG = {"indentFirstLine": dim(0), "indentStart": dim(36), "indentEnd": dim(36)}
WARNING = (
    "Warning: the format file's block_quote first-line indent (0 in) is less than its left indent "
    "(0.5 in), so a block quote's first line starts to the left of the rest: both are measured "
    "from the margin.")


def test_a_format_whose_block_quote_hangs_is_warned_of_and_changes_no_exit_code_or_count(
        doc_format, fake):
    quoting(doc_format, ["Body text.", Para(QUOTE, HUNG)])
    doc_format.file.write_text(json.dumps(HANGING), encoding="utf-8")
    result = doc_format()
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines() == ["Format: everything matches.", WARNING]


def test_fix_warns_of_a_hanging_block_quote_once_and_sets_it(doc_format, fake):
    quoting(doc_format, ["Body text.", QUOTE])
    doc_format.file.write_text(json.dumps(HANGING), encoding="utf-8")
    result = doc_format("--fix")
    assert result.code == 0
    assert result.out.splitlines().count(WARNING) == 1
    assert result.out.splitlines()[-1] == "Format: everything matches."


# beyond-ai's Request 19.
def test_fix_takes_page_breaks_off_body_text_and_empty_paragraphs_and_keeps_the_headings(
        doc_format, fake):
    doc_format.file.write_text(json.dumps(NO_BREAKS), encoding="utf-8")
    doc_format.document([Para("Chapter 1: A start", dict(H2, **BROKEN)), Para("Body text.", BROKEN),
                         Para("An item.", dict(LISTED, **BROKEN), {"listId": "list-1"}),
                         Para(QUOTE, dict(SET_OFF, **BROKEN)), Para("", BROKEN), "More."])
    before = fake.paragraphs(DOC_ID)
    result = doc_format("--fix")
    assert (result.code, result.err) == (0, "")
    assert "(an empty paragraph): page break before off" in result.out
    assert fake.writes() == [CHANGE]
    assert fake.paragraphs(DOC_ID) == before
    assert [spec.style.get("pageBreakBefore") if isinstance(spec, Para) else None
            for spec in fake.structured(DOC_ID)] == [True, False, False, False, False, None]
    assert doc_format().out == "Format: everything matches.\n"

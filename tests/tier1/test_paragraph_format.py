"""One paragraph, named by its words, set to a part of a house format, for set-paragraph. Invented
text only."""
import pytest

from googledocstools.paragraph_format import ParagraphProblem, chosen, settings
from tests.conftest import DELETED, FOOTNOTE, INSERTED, Listed, Para, Styled
from tests.tier1.test_doc_format import H2, QUOTE, QUOTED, SET_OFF, dim, document, noted

WORDS = "long quotation"
MARKED = [("It was a long quotation, ", {}), ("invented", {"italic": True}), (" here.", {}),
          (FOOTNOTE, {"footnote": "n-1"})]


def test_the_paragraph_holding_the_words_is_found_with_its_text_and_marks():
    found = chosen(noted(["Body text.", Para(MARKED, {}), "More."], {"n-1": [" A note."]}), WORDS)
    assert (found.text, found.marks) == (QUOTE, ["n-1"])
    assert (found.structural["startIndex"], found.structural["endIndex"]) == (12, 53)


def test_its_text_is_read_as_with_suggestions_accepted():
    found = chosen(document([[("It was a long quotation", {}), (" cut", {DELETED: ["s-1"]}),
                              (" put", {INSERTED: ["s-2"]}), (" in.", {})]]), WORDS)
    assert found.text == "It was a long quotation put in."


@pytest.mark.parametrize("paragraphs,told", [
    (["Body text."], ('"long quotation" is not in the document. Copy the words exactly, from within '
     "one paragraph.")),
    ([QUOTE, QUOTE], ('"long quotation" is in the document 2 times, and must be there exactly once: '
     "give more of the words.")),
    ([[("It was a ", {}), ("long quotation", {INSERTED: ["s-1"]}), (".", {})]],
     '"long quotation" touches text in a pending suggestion; accept or reject it first.'),
    ([[("It was a long ", {}), ("new ", {INSERTED: ["s-1"]}), ("quotation.", {})]],
     '"long quotation" touches text in a pending suggestion; accept or reject it first.'),
    ([[("It was a long quot", {}), ("ation", {DELETED: ["s-1"]}), (".", {})]],
     '"long quotation" touches text in a pending suggestion; accept or reject it first.'),
    ([Para("A long quotation", H2)], ('The paragraph holding "long quotation" is a heading 2: only '
     "body text and block quotes can be set.")),
    ([Para("A long quotation", {"namedStyleType": "TITLE"})],
     ('The paragraph holding "long quotation" is a title: only body text and block quotes can be '
     "set.")),
    ([Styled("SUBTITLE", "A long quotation")], ('The paragraph holding "long quotation" is of the '
     "kind SUBTITLE: only body text and block quotes can be set.")),
    ([Listed("A long quotation")], ('The paragraph holding "long quotation" is a list item: only '
     "body text and block quotes can be set.")),
    (["\tA long quotation."], ('The paragraph holding "long quotation" starts with a tab: take it '
     "out first, or its first line would start past its indent.")),
    ([Para([("A long quotation.", {}), ("", {DELETED: ["s-1"]})])],
     ('The end of the paragraph holding "long quotation" is in a pending suggestion; accept or '
     "reject it first.")),
])
def test_words_that_do_not_say_one_paragraph_that_can_be_set_are_refused(paragraphs, told):
    with pytest.raises(ParagraphProblem) as refused:
        chosen(document(paragraphs), WORDS)
    assert str(refused.value) == told


def test_a_paragraph_whose_format_is_already_in_a_suggestion_is_refused():
    found = document([QUOTE])
    found["body"]["content"][1]["paragraph"]["suggestedParagraphStyleChanges"] = {"s-1": {}}
    with pytest.raises(ParagraphProblem) as refused:
        chosen(found, WORDS)
    assert str(refused.value) == (
        'The paragraph holding "long quotation" has a suggested change of format already; accept '
        "or reject it first.")


def test_only_what_does_not_match_is_set_and_only_in_that_paragraph():
    found = noted(["Body text.", Para(MARKED, {}), "More."], {"n-1": [" A note."]})
    said, requests = settings(found, chosen(found, WORDS), QUOTED, "block_quote")
    assert said == ["first-line indent 0 in", "left indent 0.5 in", "right indent 0.5 in"]
    assert requests == [{"updateParagraphStyle": {
        "range": {"startIndex": 12, "endIndex": 53},
        "paragraphStyle": {"indentFirstLine": dim(0), "indentStart": dim(36), "indentEnd": dim(36)},
        "fields": "indentFirstLine,indentStart,indentEnd"}}]


def test_a_block_quote_set_as_body_text_gets_the_bodys_indents_back():
    found = document([Para(QUOTE, SET_OFF)])
    said, requests = settings(found, chosen(found, WORDS), QUOTED, "body")
    assert said == ["first-line indent 0.5 in", "left indent 0 in", "right indent 0 in"]
    assert requests[0]["updateParagraphStyle"]["paragraphStyle"] == {
        "indentFirstLine": dim(36), "indentStart": dim(0), "indentEnd": dim(0)}


def test_a_paragraph_already_in_the_format_has_nothing_to_set():
    found = document([Para(QUOTE, SET_OFF)])
    assert settings(found, chosen(found, WORDS), QUOTED, "block_quote") == ([], [])


def test_a_font_set_keeps_the_pieces_own_bold():
    arial = {"weightedFontFamily": {"fontFamily": "Arial"}}
    found = document([Para([("It was a ", arial), ("long quotation", dict(arial, bold=True)),
                            (".", arial)], SET_OFF)])
    said, requests = settings(found, chosen(found, WORDS), QUOTED, "block_quote")
    assert said == ["font Times New Roman"]
    assert requests[1]["updateTextStyle"]["textStyle"] == {"bold": True}

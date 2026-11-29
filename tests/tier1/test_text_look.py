"""Words of a document underlined, or plain again, for set-text. Invented text only."""
import json

import pytest

from googledocstools.text_look import (
    ListError,
    Phrase,
    PhraseProblems,
    locate,
    parse_list,
    report,
    requests,
    wrong_after,
)
from tests.conftest import DELETED, FOOTNOTE, INSERTED, RELOOKED, Para, described

UNDERLINED = {"underline": True}
LINK = {"link": {"url": "https://example.org/"}, "underline": True}


def phrases(*items):
    return parse_list(json.dumps(list(items)))


def found(paragraphs, *items, underline=True):
    return locate(described(paragraphs), phrases(*items), underline)


def test_a_list_is_read_with_its_paragraphs_words_and_its_ids():
    assert phrases({"find": "a phrase"},
                   {"id": "U2", "find": "x", "in": "some words", "occurrence": 2, "why": "said so",
                    "where": "body"}) == [
        Phrase(1, "", "a phrase", None, None), Phrase(2, "U2", "x", "some words", 2)]
    assert [phrase.name for phrase in phrases({"find": "a"}, {"find": "b", "id": "U2"})] == [
        "phrase 1", "U2"]


@pytest.mark.parametrize("item,fault", [
    ({}, 'phrase 1: "find" must be text and not empty'),
    ({"find": ""}, 'phrase 1: "find" must be text and not empty'),
    ({"find": " "}, 'phrase 1: "find" must be text and not empty'),
    ({"find": "a\nb"}, 'phrase 1: "find" holds a line break; a phrase must stay within one paragraph'),
    ({"find": "a", "in": ""}, 'phrase 1: "in" must be text and not empty'),
    ({"find": "a", "in": 3}, 'phrase 1: "in" must be text and not empty'),
    ({"find": "a", "in": "b\rc"}, ('phrase 1: "in" holds a line break; a phrase must stay within one '
                                  "paragraph")),
    ({"find": "a", "occurrence": 0}, 'phrase 1: "occurrence" must be a whole number, 1 or more'),
    ({"find": "a", "occurrence": True}, 'phrase 1: "occurrence" must be a whole number, 1 or more'),
    ({"find": "a", "replace": "b"}, 'phrase 1: unknown key "replace"'),
    ({"find": "a", "where": "notes"}, ("phrase 1: \"where\" may only be body here: a Google Doc's "
                                      "notes are not set")),
    ({"find": "a", "id": 3}, 'phrase 1: "id" must be text'),
    ({"find": "a", "why": 3}, 'phrase 1: "why" must be text'),
    ("a", 'phrase 1: must be an object with "find"'),
])
def test_each_fault_in_a_list_is_named(item, fault):
    with pytest.raises(ListError) as refused:
        phrases(item)
    assert fault in refused.value.problems


def test_every_fault_of_every_phrase_is_named_by_its_id():
    with pytest.raises(ListError) as refused:
        phrases({"find": ""}, {"id": "U2", "find": "a", "occurrence": "1", "extra": 1})
    assert refused.value.problems == [
        'phrase 1: "find" must be text and not empty', 'U2: unknown key "extra"',
        'U2: "occurrence" must be a whole number, 1 or more']


@pytest.mark.parametrize("text,fault", [
    ("[", "not JSON"), ("{}", "the file must hold a JSON list"), ("[]", "no phrases in it")])
def test_a_file_that_is_not_a_list_of_phrases_is_refused(text, fault):
    with pytest.raises(ListError) as refused:
        parse_list(text)
    assert fault in refused.value.problems[0]


def test_phrases_are_placed_in_the_order_given_and_only_their_underline_is_asked_for():
    located = found(["One plain phrase here.", "Another one."], {"find": "Another"},
                    {"find": "plain phrase"})
    assert requests(located, True) == [
        {"updateTextStyle": {"range": {"startIndex": 24, "endIndex": 31},
                             "textStyle": {"underline": True}, "fields": "underline"}},
        {"updateTextStyle": {"range": {"startIndex": 5, "endIndex": 17},
                             "textStyle": {"underline": True}, "fields": "underline"}}]
    assert [report(one) for one in located] == [
        "phrase 1 | [Another] one. |", "phrase 2 | One [plain phrase] here. |"]


def test_positions_count_as_google_counts_them():
    located = found(["🐿️ a phrase"], {"find": "phrase"})
    assert requests(located, True)[0]["updateTextStyle"]["range"] == {
        "startIndex": 7, "endIndex": 13}


def test_taking_it_off_asks_for_no_underline():
    located = found([[("a ", {}), ("phrase", UNDERLINED)]], {"find": "phrase"}, underline=False)
    assert requests(located, False)[0]["updateTextStyle"]["textStyle"] == {"underline": False}


def test_a_phrase_may_cross_bold_and_italic_and_lie_in_a_table():
    document = described(["Text.", [("a ", {}), ("bold", {"bold": True}), (" phrase", {})]])
    inside = document["body"]["content"].pop()
    document["body"]["content"].append({"startIndex": 7, "endIndex": 22, "table": {"tableRows": [
        {"tableCells": [{"content": [inside]}]}]}})
    (one,) = locate(document, phrases({"find": "bold phrase"}), True)
    assert (one.start, one.end) == (9, 20)


THREE = ["A common pair here.", "Then a common pair, and a common pair again."]


@pytest.mark.parametrize("item,start", [
    ({"find": "common pair", "occurrence": 2}, 28), ({"find": "common pair", "in": "A common"}, 3),
    ({"find": "common pair", "in": "Then", "occurrence": 2}, 47)])
def test_a_phrase_there_more_than_once_is_named_by_its_paragraph_or_its_occurrence(item, start):
    assert [one.start for one in found(THREE, item)] == [start]


@pytest.mark.parametrize("paragraphs,item,fault", [
    (THREE, {"find": "common pair"},
     'phrase 1: "common pair" is in the document 3 times; say which with "in" or "occurrence"'),
    (THREE, {"find": "common pair", "in": "Then"}, ('phrase 1: "common pair" is in the paragraph '
     'holding "Then" 2 times; say which with "occurrence"')),
    (THREE, {"find": "common pair", "occurrence": 4},
     'phrase 1: "common pair" is in the document 3 times, so there is no occurrence 4'),
    (THREE, {"find": "here", "in": "here", "occurrence": 2}, ('phrase 1: "here" is in the paragraph '
     'holding "here" 1 time, so there is no occurrence 2')),
    (THREE, {"find": "not there"}, ('phrase 1: "not there" is not in the document (a phrase cannot run '
     "across a paragraph break, a footnote mark, a chip or a picture)")),
    (THREE, {"find": "here", "in": "Then"}, ('phrase 1: "here" is not in the paragraph holding "Then" '
     "(a phrase cannot run across a paragraph break, a footnote mark, a chip or a picture)")),
    (THREE, {"find": "here", "in": "nowhere"}, 'phrase 1: no paragraph holds "nowhere"'),
    (THREE, {"find": "here", "in": "common"},
     'phrase 1: 2 paragraphs hold "common"; "in" must be words of one'),
    ([[("a ", {}), ("phrase", {INSERTED: ["s"]})]], {"find": "phrase"}, ('phrase 1: "phrase" touches text '
     "in a pending suggestion; accept or reject it first")),
    ([[("a ph", {}), ("new", {INSERTED: ["s"]}), ("rase", {})]], {"find": "phrase"}, ('phrase 1: "phrase" '
     "touches text in a pending suggestion; accept or reject it first")),
    ([[("a ", {}), ("phrase", {DELETED: ["s"]})]], {"find": "phrase"}, ('phrase 1: "phrase" touches text '
     "in a pending suggestion; accept or reject it first")),
    ([[("a ", {}), ("phrase", {RELOOKED: {"s": {"underline": True}}})]], {"find": "a phrase"},
     ('phrase 1: "a phrase" has a suggested underline already (or one suggested off); accept or reject '
     "it first")),
    ([[("a ", {}), ("linked", LINK), (" phrase", {})]], {"find": "linked phrase"},
     'phrase 1: "linked phrase" touches a link, which Google underlines itself'),
    ([Para([("a phrase", {}), ("", {DELETED: ["s"]})])], {"find": "phrase"},
     ('phrase 1: the end of the paragraph holding "phrase" is in a pending suggestion; accept or reject '
     "it first")),
])
def test_a_phrase_that_does_not_say_words_that_can_be_set_is_refused(paragraphs, item, fault):
    with pytest.raises(PhraseProblems) as refused:
        found(paragraphs, item)
    assert refused.value.problems == [fault]


def test_a_suggested_look_other_than_the_underline_is_no_bar():
    assert found([[("a phrase", {RELOOKED: {"s": {"bold": True}}})]], {"find": "phrase"})


def test_every_fault_is_named_and_phrases_that_overlap_are_refused():
    with pytest.raises(PhraseProblems) as refused:
        found(["One plain phrase here."], {"find": "plain phrase"}, {"find": "nowhere"},
              {"id": "U3", "find": "phrase here"}, {"find": "One"})
    assert refused.value.problems == [
        ('phrase 2: "nowhere" is not in the document (a phrase cannot run across a paragraph break, a '
        "footnote mark, a chip or a picture)"),
        'phrase 1 and U3 overlap: "plain phrase" and "phrase here"']


def test_words_already_so_are_known_and_asked_for_no_more():
    paragraphs = [[("an ", {}), ("underlined", UNDERLINED), (" phrase", {})]]
    (one, other) = found(paragraphs, {"find": "underlined"}, {"find": "phrase"})
    assert (one.already, other.already) == (True, False)
    assert len(requests([one, other], True)) == 1
    (part,) = found(paragraphs, {"find": "underlined phrase"})
    assert part.already is False
    (plain,) = found(paragraphs, {"find": "phrase"}, underline=False)
    assert plain.already is True


def test_an_underline_the_named_style_gives_counts():
    document = described(["a phrase"])
    document["namedStyles"] = {"styles": [
        {"namedStyleType": "NORMAL_TEXT", "textStyle": {"underline": True}}]}
    assert locate(document, phrases({"find": "phrase"}), True)[0].already is True
    assert locate(document, phrases({"find": "phrase"}), False)[0].already is False


def after(paragraphs, document, underline=True):
    located = found(document, {"find": "phrase"}, underline=underline)
    return [one.phrase.name for one in wrong_after(described(paragraphs), located, underline)]


MARK = (FOOTNOTE, {"footnote": "n-1"})


def test_afterwards_each_phrase_must_be_so_and_its_paragraph_as_it_was():
    before = [[("a phrase here", {}), MARK]]
    right = [[("a ", {}), ("phrase", UNDERLINED), (" here", {}), MARK]]
    assert after(right, before) == []
    assert after(before, before) == ["phrase 1"]  # not underlined
    assert after([[("a ", {}), ("phrase", UNDERLINED), (" there", {}), MARK]], before) == ["phrase 1"]
    assert after([[("a ", {}), ("phrase", UNDERLINED), (" here", {})]], before) == ["phrase 1"]
    assert after([[("a ", {}), ("phr", UNDERLINED), ("ase here", {}), MARK]], before) == ["phrase 1"]
    assert after(right, right, underline=False) == ["phrase 1"]
    assert after(before, right, underline=False) == []


def test_afterwards_is_read_with_the_paragraphs_suggestions_accepted():
    before = [[("a ", {}), ("cut ", {DELETED: ["s"]}), ("put ", {INSERTED: ["s"]}), ("phrase", {})]]
    assert after([[("a put ", {}), ("phrase", UNDERLINED)]], before) == []


def test_a_paragraph_that_stands_twice_must_have_its_phrase_so_in_one_of_them():
    located = found(["a phrase", "a phrase"], {"find": "phrase", "occurrence": 2})
    document = described(["a phrase", [("a ", {}), ("phrase", UNDERLINED)]])
    assert wrong_after(document, located, True) == []

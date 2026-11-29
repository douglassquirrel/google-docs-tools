"""Finding edits in a document and building the change, for edit-doc. Invented text only."""
import pytest

from googledocstools.edit_list import Edit
from googledocstools.editing import (
    EditProblems,
    check_after,
    locate,
    narrowed,
    report,
    requests,
    uncheckable,
)
from tests.conftest import DELETED, INSERTED, PICTURE, described


def edit(find, replace, occurrence=None, number=1, id=""):
    return Edit(number, id, find, replace, occurrence, "")


@pytest.mark.parametrize("find,replace,expected", [
    ("the quick fox", "the slow fox", (4, "quick", "slow")),
    ("the cat sat", "the cat", (7, " sat", "")),
    ("a b", "a x b", (2, "", "x ")),
    ("teh", "the", (0, "teh", "the")),
    ("one two three", "one too three", (4, "two", "too")),
    ("dog.", "dogs.", (0, "dog.", "dogs.")),
    ("x y", "y", (0, "x ", "")),
])
def test_only_the_words_that_change_are_changed(find, replace, expected):
    assert narrowed(find, replace) == expected


def test_an_edit_is_found_within_a_paragraph_across_differently_styled_pieces():
    document = described([
        "First paragraph.",
        [("A ", {}), ("bold", {"bold": True}), (" word here.", {})],
    ])
    found = locate(document, [edit("bold word", "strong word")])
    assert [(f.start, f.old, f.new) for f in found] == [(20, "bold", "strong")]


def test_occurrence_picks_the_nth_in_document_order():
    document = described(["one and one", "and one"])
    found = locate(document, [edit("one", "two", occurrence=3)])
    assert found[0].start == 1 + 12 + 4  # the second paragraph starts at 13


def test_problems_are_all_found_before_anything_is_changed():
    document = described(["one and one", "only once", [("pending", {INSERTED: ["s1"]}),
                                                       (" text", {})]])
    with pytest.raises(EditProblems) as raised:
        locate(document, [
            edit("missing", "x", number=1),
            edit("one", "two", number=2, id="E2"),
            edit("one", "two", occurrence=3, number=3),
            edit("pending text", "x", number=4),
        ])
    assert raised.value.problems == [
        ('edit 1: "missing" is not in the document (an edit cannot run across a paragraph '
        "break, a footnote mark, a chip or a picture)"),
        'E2: "one" is in the document 2 times; say which with "occurrence"',
        'edit 3: "one" is in the document 2 times, so there is no occurrence 3',
        ('edit 4: "pending text" touches text in a pending suggestion; accept or reject it '
        "first"),
    ]


def test_text_struck_out_in_a_pending_suggestion_cannot_be_edited_either():
    document = described([[("keep ", {}), ("struck", {DELETED: ["s1"]})]])
    with pytest.raises(EditProblems):
        locate(document, [edit("struck", "x")])


def test_edits_that_overlap_are_refused():
    document = described(["alpha beta gamma"])
    with pytest.raises(EditProblems) as raised:
        locate(document, [edit("alpha beta", "a b", number=1), edit("beta gamma", "b g", number=2)])
    assert raised.value.problems == [("edit 1 and edit 2 overlap: \"alpha beta\" and "
                                     "\"beta gamma\"")]


def test_a_picture_breaks_the_text_so_nothing_is_found_across_it():
    document = described([[("before", {}), (PICTURE, {"source": "https://img.example/a.png"}),
                           ("after", {})]])
    with pytest.raises(EditProblems):
        locate(document, [edit("beforeafter", "x")])
    assert locate(document, [edit("after", "later")])[0].start == 8


def test_text_with_characters_outside_the_basic_plane_is_placed_in_utf16_units():
    document = described(["🐿️ squirrel here"])
    found = locate(document, [edit("squirrel", "rodent")])
    assert found[0].start == 1 + 3 + 1


def test_the_requests_go_from_the_end_backwards_each_a_delete_then_an_insert():
    document = described(["one two three", "four five"])
    found = locate(document, [edit("two", "2", number=1), edit("five", "5", number=2),
                              edit("three", "three and more", number=3)])
    assert requests(found) == [
        {"deleteContentRange": {"range": {"startIndex": 20, "endIndex": 24}}},
        {"insertText": {"location": {"index": 20}, "text": "5"}},
        {"insertText": {"location": {"index": 14}, "text": " and more"}},
        {"deleteContentRange": {"range": {"startIndex": 5, "endIndex": 8}}},
        {"insertText": {"location": {"index": 5}, "text": "2"}},
    ]


def test_each_edit_is_reported_with_three_words_either_side():
    document = described(["one two three four five six seven eight nine"])
    found = locate(document, [edit("five", "5", id="E3"), edit("one", "", number=2),
                              edit("nine", "nine, ten", number=3)])
    assert [report(f) for f in found] == [
        "E3 | …two three four [five → 5] six seven eight… |",
        "edit 2 | [one → ] two three four… |",
        "edit 3 | …six seven eight [nine → nine, ten] |",
    ]


def test_after_the_change_each_edit_is_looked_for_with_its_surroundings():
    before = described(["The quick fox jumps.", "Second one."])
    found = locate(before, [edit("quick", "slow", number=1), edit("Second", "Third", number=2)])
    after = described(["The slow fox jumps.", "Second one."])
    assert check_after(after, found) == [found[1]]
    assert check_after(described(["The slow fox jumps.", "Third one."]), found) == []


def test_the_words_either_side_are_shown_when_an_edit_starts_or_ends_inside_a_word():
    document = described(["one and one and one"])
    found = locate(document, [edit(" and one", "", occurrence=2)])
    assert report(found[0]) == "edit 1 | one and one[ and one → ] |"
    found = locate(described(["Keep this here."]), [edit("this here", "this right here")])
    assert report(found[0]) == "edit 1 | Keep this [ → right ]here. |"


def test_an_edit_is_found_in_a_table_cell_in_its_place():
    document = described(["Before the table."])
    cell = {"startIndex": 20, "endIndex": 30, "paragraph": {"elements": [
        {"startIndex": 20, "endIndex": 30, "textRun": {"content": "cell text\n"}}]}}
    document["body"]["content"].append({"startIndex": 19, "endIndex": 31, "table": {
        "tableRows": [{"tableCells": [{"content": [cell]}]}]}})
    found = locate(document, [edit("cell text", "cell words")])
    assert (found[0].start, found[0].old, found[0].new) == (25, "text", "words")


def test_words_already_under_a_suggestion_are_said_to_be_so_not_missing():
    # As seen at Google on 16 November 2026: a suggested insertion stands just before the
    # words it would replace, which stay, marked for deletion.
    document = described([[("Chestnut ", {}), ("–", {INSERTED: ["s1"]}), ("-", {DELETED: ["s1"]}),
                           (" one", {})]])
    for find in ("Chestnut - one", "Chestnut – one"):
        with pytest.raises(EditProblems) as raised:
            locate(document, [edit(find, "x")])
        assert raised.value.problems == [
            'edit 1: "%s" touches text in a pending suggestion; accept or reject it first' % find]
    later = described([[("pending", {INSERTED: ["s2"]})], "Chestnut and more."])
    with pytest.raises(EditProblems) as raised:
        locate(later, [edit("missing words", "x")])
    assert "is not in the document" in raised.value.problems[0]


# beyond-ai's Request 21: an edit's surroundings are those with the whole list made.
def after_all(paragraphs, edits, wanted):
    """The edits said not to be there, in a document that reads as wanted."""
    located = locate(described(paragraphs), [edit(find, replace, number=n + 1)
                                             for n, (find, replace) in enumerate(edits)])
    return [one.edit.number for one in check_after(described(wanted), located)]


BOLD_START = [("Bold opening.", {"bold": True}), (" Then plain words.", {})]


@pytest.mark.parametrize("paragraphs,edits,wanted", [
    ([BOLD_START], [("Bold opening.", ""), (" Then plain words.", "Wholly new text")],
     ["Wholly new text"]),
    ([[("Plain words, ", {}), ("italic end.", {"italic": True})]],
     [("Plain words, ", "New words."), ("italic end.", "")], ["New words."]),
    ([BOLD_START, "Next. A line."], [("Bold opening.", ""), (" Then plain words.", "New"),
                                     ("Next.", ""), (" A line.", "Also new")], ["New", "Also new"]),
    (["One two three four."], [("One", "1"), ("three", "3")], ["1 two 3 four."]),
    (["One two three four."], [("three", "3"), ("One", "1")], ["1 two 3 four."]),
])
def test_edits_near_each_other_are_found_among_each_others_new_words(paragraphs, edits, wanted):
    assert after_all(paragraphs, edits, wanted) == []


def test_an_edit_not_made_near_one_that_was_is_still_said():
    edits = [("One", "1"), ("three", "3")]
    assert after_all(["One two three four."], edits, ["One two three four."]) == [1, 2]
    assert after_all(["One two three four."], edits, ["1 two 3 fourteen."]) == [1, 2]
    assert after_all([BOLD_START], [("Bold opening.", ""), (" Then plain words.", "New text")],
                     ["Bold opening.New text"]) == [1]


def test_surroundings_still_stop_at_text_in_a_suggestion():
    located = locate(described([[("One ", {}), ("gone ", {DELETED: ["s"]}), ("two three.", {})]]),
                     [edit("two", "2"), edit("three", "3", number=2)])
    assert check_after(described(["One 2 3."]), located) == []
    assert [one.check_before for one in located] == ["", "2 "]


def test_an_emptied_paragraph_is_told_by_its_words_being_gone():
    edits = [("Gone.", "")]
    assert after_all(["Gone.", "Kept."], edits, ["Kept."]) == []
    assert after_all(["Gone.", "Kept."], edits, ["Gone.", "Kept."]) == [1]


def test_an_edit_that_leaves_nothing_to_look_for_is_known():
    located = locate(described(["Gone.", "Kept, all but this.", "Gone.", "Other words."]),
                     [edit("Gone.", "", occurrence=1), edit(" this", "", number=2),
                      edit("Other words.", "", number=3)])
    assert [uncheckable(one) for one in located] == [True, False, False]

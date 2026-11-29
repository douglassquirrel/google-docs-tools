"""One paragraph, named by its words, set to a part of a house format, for set-paragraph. Pure: the
document is as the Docs API describes it. What is checked and set is check-doc-format's own."""
from collections import namedtuple

from googledocstools.doc_format import SHOWN_PART, _paragraph, _part, _plain, _Styles
from googledocstools.document import _paragraphs_in
from googledocstools.editing import stretches, under_a_suggestion
from googledocstools.notes import beginning

# The paragraph: as the document describes it, its first words, and, as with its pending suggestions
# accepted, its text and the ids of the footnotes whose marks are in it.
Chosen = namedtuple("Chosen", "structural beginning text marks")


class ParagraphProblem(Exception):
    """The words do not say one paragraph that can be set. Worded for the person."""


def _holding(described, words):
    """The paragraph holding the words, once, within one stretch of its text."""
    touches = '"%s" touches text in a pending suggestion; accept or reject it first.' % words
    texts = stretches(described)
    places = []
    for stretch in texts:
        text = "".join(character.text for character in stretch)
        at = text.find(words)
        while at >= 0:
            places.append(stretch[at:at + len(words)])
            at = text.find(words, at + len(words))
    if not places and under_a_suggestion(texts, words):
        raise ParagraphProblem(touches)
    if not places:
        raise ParagraphProblem('"%s" is not in the document. Copy the words exactly, from within '
                               "one paragraph." % words)
    if len(places) > 1:
        raise ParagraphProblem('"%s" is in the document %d times, and must be there exactly once: '
                               "give more of the words." % (words, len(places)))
    if any(character.suggested for character in places[0]):
        raise ParagraphProblem(touches)
    at = places[0][0].index
    return next(structural for structural in _paragraphs_in(described["body"]["content"])
                if structural["startIndex"] <= at < structural["endIndex"])


def _accepted(paragraph):
    """The paragraph's text, and its footnote marks, as with every suggestion accepted."""
    text, marks = "", []
    for element in paragraph["elements"]:
        for piece in element.values():
            if isinstance(piece, dict) and piece.get("suggestedDeletionIds"):
                break
        else:
            text += element.get("textRun", {}).get("content", "")
            if "footnoteReference" in element:
                marks.append(element["footnoteReference"].get("footnoteId"))
    return text.rstrip("\n"), marks


def chosen(described, words):
    """The one paragraph holding the words, or ParagraphProblem: not there once, in a pending
    suggestion, or not body text."""
    structural = _holding(described, words)
    paragraph = structural["paragraph"]
    part = _part(paragraph)
    if part != "body":
        kind = paragraph.get("paragraphStyle", {}).get("namedStyleType")
        raise ParagraphProblem('The paragraph holding "%s" is %s: only body text and block quotes '
                               "can be set." % (words, "a list item" if part == "list" else
                                                "a " + SHOWN_PART[part] if part else
                                                "of the kind " + kind))
    last = paragraph["elements"][-1].get("textRun", {})
    if last.get("suggestedDeletionIds") or last.get("suggestedInsertionIds"):
        raise ParagraphProblem('The end of the paragraph holding "%s" is in a pending suggestion; '
                               "accept or reject it first." % words)
    if paragraph.get("suggestedParagraphStyleChanges"):
        raise ParagraphProblem('The paragraph holding "%s" has a suggested change of format '
                               "already; accept or reject it first." % words)
    text, marks = _accepted(paragraph)
    if text.lstrip(" ").startswith("\t"):
        raise ParagraphProblem('The paragraph holding "%s" starts with a tab: take it out first, '
                               "or its first line would start past its indent." % words)
    return Chosen(structural, beginning(text), text, marks)


def settings(described, found, fmt, part):
    """What the paragraph must have set to have the format's part, as it is said and as the
    requests that set it; both empty when it has it."""
    _, fixes = _paragraph(_Styles(described), found.structural, part, fmt[part], None,
                          found.beginning, None)
    return (fixes[0].said, fixes[0].requests) if fixes else ([], [])


def listed(text, fmt):
    """Whether text starts with the opening words of a block quote that the format lists."""
    return any(_plain(text).startswith(_plain(words))
               for words in fmt.get("block_quote", {}).get("paragraphs", []))

"""Words of a document underlined, or plain again, for set-text: the list of phrases read, each
found in the document, the one change that sets them, and the check afterwards. Pure: the document is
as the Docs API describes it. Only the underline is ever set.

The list is the shape of edit-doc's, without "replace", and with "in": words of the phrase's paragraph.
"""
import json
from collections import namedtuple

from googledocstools.doc_format import _Styles
from googledocstools.document import _paragraphs_in, units
from googledocstools.editing import _words_after, _words_before, stretches, under_a_suggestion

KEYS = ("id", "where", "find", "in", "occurrence", "why")
CANNOT = "(a phrase cannot run across a paragraph break, a footnote mark, a chip or a picture)"


class Phrase(namedtuple("Phrase", "number id find within occurrence")):
    """Words to set; number is their place in the file, from 1, within is their paragraph's words."""

    @property
    def name(self):
        """How messages name it: its id, else its place."""
        return self.id or "phrase %d" % self.number


# A phrase in the document: from start to end, whether it has the look already, the words beside it as
# they are shown, its paragraph as with suggestions accepted (a list of what stands in it, piece by
# piece), and where in that it begins.
Placed = namedtuple("Placed", "phrase start end already shown_before shown_after content begins")


class ListError(Exception):
    """The list cannot be used: problems names every fault in it."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


class PhraseProblems(Exception):
    """Some phrases cannot be set: problems names each, with why."""

    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


def _faults(item):
    """Everything wrong with one phrase, in words for the person who wrote the file."""
    faults = ['unknown key "%s"' % key for key in item if key not in KEYS]
    for key in ("id", "why"):
        if not isinstance(item.get(key, ""), str):
            faults.append('"%s" must be text' % key)
    for key in ("find", "in"):
        value = item.get(key)
        if key == "in" and key not in item:
            continue
        if not isinstance(value, str) or not value.strip():
            faults.append('"%s" must be text and not empty' % key)
        elif "\n" in value or "\r" in value:
            faults.append('"%s" holds a line break; a phrase must stay within one paragraph' % key)
    if item.get("where", "body") != "body":
        faults.append('"where" may only be body here: a Google Doc\'s notes are not set')
    occurrence = item.get("occurrence", 1)
    if type(occurrence) is not int or occurrence < 1:
        faults.append('"occurrence" must be a whole number, 1 or more')
    return faults


def parse_list(text):
    """The phrases in a list's text, or ListError naming every fault."""
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ListError(["not JSON: %s" % error])
    if not isinstance(data, list):
        raise ListError(["the file must hold a JSON list of phrases, [{...}, {...}]"])
    if not data:
        raise ListError(["the list has no phrases in it"])
    phrases, problems = [], []
    for number, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            problems.append('phrase %d: must be an object with "find"' % number)
            continue
        named = item.get("id") if isinstance(item.get("id"), str) and item.get("id") else (
            "phrase %d" % number)
        faults = _faults(item)
        problems += ["%s: %s" % (named, fault) for fault in faults]
        if not faults:
            phrases.append(Phrase(number, item.get("id", ""), item["find"], item.get("in"),
                                  item.get("occurrence")))
    if problems:
        raise ListError(problems)
    return phrases


def _matches(paragraphs, words):
    """Each place the words stand: (the paragraph, its stretch of text, where in that)."""
    found = []
    for structural in paragraphs:
        for stretch in _stretches_of(structural):
            text = "".join(character.text for character in stretch)
            at = text.find(words)
            while at >= 0:
                found.append((structural, stretch, at))
                at = text.find(words, at + len(words))
    return found


def _stretches_of(structural):
    return stretches({"body": {"content": [structural]}})


def _whole(structural):
    """A paragraph's text, what is in a suggestion included."""
    return "".join(element.get("textRun", {}).get("content", "")
                   for element in structural["paragraph"]["elements"]).rstrip("\n")


def _is_underlined(styles, structural, run):
    kind = structural["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
    return bool(styles.value(kind, "textStyle", run.get("textStyle", {}),
                             lambda style: style.get("underline"), False))


def _content(styles, structural):
    """What stands in a paragraph as with its suggestions accepted, piece by piece: (a character, or
    a name for what is not text, where it is, whether it is underlined)."""
    held = []
    for element in structural["paragraph"]["elements"]:
        at = element.get("startIndex", 0)
        if any(isinstance(piece, dict) and piece.get("suggestedDeletionIds")
               for piece in element.values()):
            continue
        if "textRun" not in element:
            mark = element.get("footnoteReference", {}).get("footnoteId", "")
            held.append(("not text " + mark, at, False))
            continue
        underlined = _is_underlined(styles, structural, element["textRun"])
        for character in element["textRun"].get("content", "").rstrip("\n"):
            held.append((character, at, underlined))
            at += units(character)
    return held


def _place(paragraphs, styles, phrase, underline):
    """The phrase placed in the document, or a fault in words (a string)."""
    where, searched = "in the document", paragraphs
    if phrase.within is not None:
        searched = [each for each in paragraphs if phrase.within in _whole(each)]
        if len(searched) != 1:
            return ('%d paragraphs hold "%s"; "in" must be words of one'
                    % (len(searched), phrase.within) if searched else
                    'no paragraph holds "%s"' % phrase.within)
        where = 'in the paragraph holding "%s"' % phrase.within
    touches = '"%s" touches text in a pending suggestion; accept or reject it first' % phrase.find
    matches = _matches(searched, phrase.find)
    if not matches:
        texts = [stretch for each in searched for stretch in _stretches_of(each)]
        return touches if under_a_suggestion(texts, phrase.find) else (
            '"%s" is not %s %s' % (phrase.find, where, CANNOT))
    times = "%d time%s" % (len(matches), "" if len(matches) == 1 else "s")
    if phrase.occurrence is None and len(matches) > 1:
        return '"%s" is %s %s; say which with %s"occurrence"' % (
            phrase.find, where, times, "" if phrase.within is not None else '"in" or ')
    if phrase.occurrence is not None and phrase.occurrence > len(matches):
        return '"%s" is %s %s, so there is no occurrence %d' % (
            phrase.find, where, times, phrase.occurrence)
    structural, stretch, at = matches[(phrase.occurrence or 1) - 1]
    words = stretch[at:at + len(phrase.find)]
    if any(character.suggested for character in words):
        return touches
    start, end = words[0].index, words[-1].index + units(words[-1].text)
    elements = structural["paragraph"]["elements"]
    runs = [element["textRun"] for element in elements if "textRun" in element
            and element["startIndex"] < end and element["endIndex"] > start]
    if any(run.get("textStyle", {}).get("link") for run in runs):
        return '"%s" touches a link, which Google underlines itself' % phrase.find
    if any(change.get("textStyleSuggestionState", {}).get("underlineSuggested")
           for run in runs for change in run.get("suggestedTextStyleChanges", {}).values()):
        return ('"%s" has a suggested underline already (or one suggested off); accept or reject it '
                "first" % phrase.find)
    last = elements[-1].get("textRun", {})
    if last.get("suggestedDeletionIds") or last.get("suggestedInsertionIds"):
        return ('the end of the paragraph holding "%s" is in a pending suggestion; accept or reject '
                "it first" % phrase.find)
    text = "".join(character.text for character in stretch)
    content = _content(styles, structural)
    return Placed(
        phrase, start, end,
        all(_is_underlined(styles, structural, run) is underline for run in runs),
        _words_before(text[:at]), _words_after(text[at + len(phrase.find):]),
        [piece for piece, _, _ in content], [index for _, index, _ in content].index(start))


def locate(described, phrases, underline):
    """Each phrase placed in the document, in the order given; PhraseProblems naming every one that
    cannot be set, and every two that overlap."""
    paragraphs = list(_paragraphs_in(described["body"]["content"]))
    styles = _Styles(described)
    placed, problems = [], []
    for phrase in phrases:
        found = _place(paragraphs, styles, phrase, underline)
        if isinstance(found, str):
            problems.append("%s: %s" % (phrase.name, found))
        else:
            placed.append(found)
    ordered = sorted(placed, key=lambda one: one.start)
    for one, other in zip(ordered, ordered[1:]):
        if other.start < one.end:
            problems.append('%s and %s overlap: "%s" and "%s"' % (
                one.phrase.name, other.phrase.name, one.phrase.find, other.phrase.find))
    if problems:
        raise PhraseProblems(problems)
    return placed


def requests(placed, underline):
    """The requests that set every phrase that has not the look already: its underline only."""
    return [{"updateTextStyle": {"range": {"startIndex": one.start, "endIndex": one.end},
                                 "textStyle": {"underline": underline}, "fields": "underline"}}
            for one in placed if not one.already]


def report(one):
    """A phrase's line, all but how it went: 'U1 | …words before[the words]words after… |'."""
    return "%s | %s[%s]%s |" % (one.phrase.name, one.shown_before, one.phrase.find,
                                one.shown_after)


def wrong_after(described, placed, underline):
    """The phrases not so in the document, read again as with suggestions accepted: not underlined
    (or not plain), or in a paragraph whose text or footnote marks are not what they were."""
    styles = _Styles(described)
    now = [_content(styles, structural)
           for structural in _paragraphs_in(described["body"]["content"])]

    def stands(one):
        ends = one.begins + len(one.phrase.find)
        return any([piece for piece, _, _ in content] == one.content
                   and all(is_so is underline for _, _, is_so in content[one.begins:ends])
                   for content in now)

    return [one for one in placed if not stands(one)]

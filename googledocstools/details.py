"""What watch-doc keeps of a document besides its text, its notes and which comments it has: the pending
suggestions, the footnotes' text, the pictures, and the words of comments; and what changed in them.
Pure: the document is as the Docs API describes it, the comments as Drive gives them.

Each is kept under Google's own id for it, which stays the same from one read to the next (seen 25
December 2026)."""
from collections import namedtuple

from googledocstools.comments import alive
from googledocstools.footnotes import texts
from googledocstools.notes import beginning
from googledocstools.snapshot import word_diff

KINDS = {"suggestedInsertionIds": "insertion", "suggestedDeletionIds": "deletion"}
NOT_TEXT = {"inlineObjectElement": "a picture", "footnoteReference": "a footnote mark",
            "person": "a person chip", "richLink": "a link chip", "equation": "an equation",
            "horizontalRule": "a rule", "pageBreak": "a page break"}
UNKNOWN = ("The last look was made before watch-doc kept suggestions, footnotes, pictures and the "
           "words of comments: changes to those are told from this look on.")

# What changed: a list of (title, lines), the lines about comments, and how much of each kind, as
# snapshot.summary takes it: (count, said of one, said of several).
Changes = namedtuple("Changes", "parts comments counts")


def _paragraphs(content):
    """Every paragraph's elements, in order, those in tables in their place; not the table of
    contents, which repeats the headings."""
    for structural in content:
        for row in structural.get("table", {}).get("tableRows", []):
            for cell in row.get("tableCells", []):
                yield from _paragraphs(cell.get("content", []))
        if "paragraph" in structural:
            yield structural["paragraph"].get("elements", [])


def _text(elements):
    return "".join(element.get("textRun", {}).get("content", "") for element in elements).strip()


def _suggestions(described):
    """Each pending insertion or deletion, as {"deletion ID": [its words, its paragraph's start]}."""
    found = {}
    contents = [described["body"]["content"]] + [
        note.get("content", []) for note in described.get("footnotes", {}).values()]
    for elements in (each for content in contents for each in _paragraphs(content)):
        here = {}  # the words of each suggestion in this paragraph
        for element in elements:
            for key, held in element.items():
                for name, kind in KINDS.items():
                    for each in held.get(name, []) if isinstance(held, dict) else []:
                        named = "%s %s" % (kind, each)
                        here[named] = here.get(named, "") + (
                            held.get("content", "") if key == "textRun" else
                            NOT_TEXT.get(key, "what is not text"))
        for named, words in here.items():
            words = words.strip() or "a line break"
            if named in found:
                found[named][0] += " / " + words
            else:
                found[named] = [words, beginning(_text(elements))]
    return found


def _pictures(described):
    """Each picture, as {its id: which it is and where}."""
    found, before = {}, ""
    for elements in _paragraphs(described["body"]["content"]):
        for element in elements:
            held = element.get("inlineObjectElement")
            if held:
                found[held["inlineObjectId"]] = "picture %d, %s" % (
                    len(found) + 1, 'after "%s"' % before if before else "at the start")
        before = beginning(_text(elements)) or before
    return found


def kept(described, comments):
    """What a snapshot keeps of all this."""
    said = {}
    for comment in alive(comments):
        for each in [comment] + alive(comment.get("replies") or []):
            said[each["id"]] = each.get("content") or ""
    return {"suggestions": _suggestions(described), "footnotes": texts(described),
            "pictures": _pictures(described), "said": said}


def _suggestion(key, held):
    what, words = key.split(" ", 1)[0], held[0]
    return '%s of %s  in: %s' % (
        what, words if words in NOT_TEXT.values() or words == "a line break" else '"%s"' % words,
        held[1])


def _edited(old, new):
    """Whether words were changed, and not only the spaces between them."""
    return old.split() != new.split()


def _comment_changes(before, now, state_before, state_now):
    """The lines about comments and replies edited or deleted, and how many of each. before is
    None where the words were not kept."""
    said, lines, counts = before or {}, [], [0, 0, 0, 0]

    def edited(which, each, named):
        if each in said and _edited(said[each], now[each]):
            counts[which] += 1
            lines.append("%s edited: %s" % (named, word_diff(said[each], now[each])))

    def deleted(which, each, named):
        counts[which] += 1
        lines.append("%s deleted%s" % (
            named, ": %s" % beginning(said[each]) if said.get(each) else ""))

    for comment, then in state_before.items():
        named = "comment %s" % comment
        if comment not in state_now:
            deleted(2, comment, named)
            continue
        edited(0, comment, named)
        for reply in then["replies"]:
            if reply in state_now[comment]["replies"]:
                edited(1, reply, "reply %s to %s" % (reply, named))
            else:
                deleted(3, reply, "reply %s to %s" % (reply, named))
    return lines, counts


def changes(before, now, state_before, state_now):
    """What changed since before, both as kept() gives them (before None: not known), and the
    comments' states as snapshot.comment_state() gives them."""
    then = before or now
    was, are = then["suggestions"], now["suggestions"]
    fresh = [key for key in are if key not in was or was[key][0] != are[key][0]]
    gone = [key for key in was if key not in are]
    suggestions = ["suggested " + _suggestion(key, are[key]) for key in fresh] + [
        "no longer suggested, so accepted or refused: " + _suggestion(key, was[key])
        for key in gone]
    was, are = then["footnotes"], now["footnotes"]
    footnotes = ['changed, after "%s": %s' % (are[each][1], word_diff(was[each][0], are[each][0]))
                 for each in are if each in was and _edited(was[each][0], are[each][0])]
    footnotes += ['new, after "%s": %s' % (are[each][1], are[each][0])
                  for each in are if each not in was]
    footnotes += ['gone, after "%s": %s' % (was[each][1], was[each][0])
                  for each in was if each not in are]
    was, are = then["pictures"], now["pictures"]
    pictures = ["new: " + are[each] for each in are if each not in was] + [
        "gone: " + was[each] for each in was if each not in are]
    comments, (edited, replies, deleted, replies_gone) = _comment_changes(
        before and before["said"], now["said"], state_before, state_now)
    return Changes(
        [("Suggestions", suggestions), ("Footnotes", footnotes), ("Pictures", pictures)], comments,
        [(len(fresh), "new suggestion", "new suggestions"),
         (len(gone), "suggestion gone", "suggestions gone"),
         (len(footnotes), "footnote changed", "footnotes changed"),
         (len(pictures), "picture changed", "pictures changed"),
         (edited, "comment edited", "comments edited"),
         (replies, "reply edited", "replies edited"),
         (deleted, "comment deleted", "comments deleted"),
         (replies_gone, "reply deleted", "replies deleted")])

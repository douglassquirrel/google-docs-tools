"""A document as text: each paragraph in markup, a blank line between (from online-publishing-tools'
check.py, 1 November 2026)."""
import re

from googledocstools.markup import render

_DROPPED = re.compile("[\x00-\x08\x0b-\x1f\ue000-\uf8ff]")  # what Google strips from text put in


def dropped(text):
    """Each character in some text that Google would leave out without a word, so that every place
    counted after it would be wrong: "a character Google would drop (U+F8FF)", once each."""
    return ["a character Google would drop (U+%04X)" % ord(each)
            for each in dict.fromkeys(_DROPPED.findall(text))]


def _hashes(kind):
    """The marks before a heading's text: one # per level, a title counting as level 1."""
    if kind == "TITLE":
        return "# "
    if kind.startswith("HEADING_"):
        return "#" * int(kind[len("HEADING_"):]) + " "
    return ""


def _block(paragraph, highlights, underlines):
    """One paragraph as a block of the document's text, or None if it has no text."""
    if paragraph.kind == "RULE":
        return "---"
    if paragraph.kind == "UNWRITTEN":
        return "<!-- not written: %s -->" % paragraph.spans[0].text
    text = render(paragraph.spans, highlights, underlines).strip()
    return paragraph.mark + _hashes(paragraph.kind) + text if text else None


def as_text(paragraphs, highlights=False, underlines=False):
    """The document as text: each paragraph in markup, a blank line between."""
    blocks = [block for block in (_block(paragraph, highlights, underlines)
                              for paragraph in paragraphs)
              if block is not None]
    return "\n\n".join(blocks) + "\n"

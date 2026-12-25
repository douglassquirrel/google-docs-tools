"""watch-doc and what changes in a document besides its text: suggestions, footnotes, pictures, and the
words of comments. Each is told once, and a snapshot from before these were kept makes nothing new."""
import json

import pytest

from googledocstools import snapshot
from tests.conftest import DELETED, FOOTNOTE, INSERTED, PICTURE
from tests.tier2.conftest import DOC_ID
from tests.tier2.test_watch_doc import NOW, _comment, _looked, _reply

PLAIN = ["The first paragraph.", [("The quick fox jumps.", {})], "The last."]


def _first_line(told):
    return "%s: %s\n" % (NOW, told)


def test_a_suggested_deletion_is_told(watch):
    _looked(watch, PLAIN)
    watch.document([PLAIN[0], [("The ", {}), ("quick ", {DELETED: ["s1"]}), ("fox jumps.", {})],
                    PLAIN[2]])
    result = watch()
    assert (result.code, result.err) == (0, "")
    assert result.out == _first_line("1 new suggestion") + (
        "== Suggestions ==\n"
        'suggested deletion of "quick"  in: The quick fox jumps.\n')
    assert watch().out == _first_line("nothing new")


def test_a_suggestion_accepted_or_refused_with_the_text_read_the_same_is_told(watch):
    _looked(watch, [[("The ", {}), ("quick ", {INSERTED: ["s1"]}), ("fox jumps.", {})]])
    watch.document(["The quick fox jumps."])
    assert watch().out == _first_line("1 suggestion gone") + (
        "== Suggestions ==\n"
        'no longer suggested, so accepted or refused: insertion of "quick"  in: '
        "The quick fox jumps.\n")


def test_a_suggestion_whose_words_grow_is_told_as_it_now_is_and_not_as_gone(watch):
    _looked(watch, [[("A ", {}), ("few", {DELETED: ["s1"]}), (" good words.", {})]])
    watch.document([[("A ", {}), ("few good", {DELETED: ["s1"]}), (" words.", {})]])
    assert watch().out == _first_line("1 new suggestion") + (
        '== Suggestions ==\nsuggested deletion of "few good"  in: A few good words.\n')


def test_a_suggested_replacement_is_two_suggestions_and_a_changed_paragraph(watch):
    _looked(watch, ["The quick fox jumps over it."])
    watch.document([[("The ", {}), ("slow", {INSERTED: ["s1"]}), ("quick", {DELETED: ["s1"]}),
                     (" fox jumps over it.", {})]])
    out = watch().out
    assert out.startswith(_first_line("1 paragraph changed, 2 new suggestions"))
    assert 'suggested insertion of "slow"' in out and 'suggested deletion of "quick"' in out


@pytest.mark.parametrize("run,said", [
    ((PICTURE, {"source": "https://img.example/a.png", DELETED: ["s1"]}), "a picture"),
    ((FOOTNOTE, {"footnote": "n1", DELETED: ["s1"]}), "a footnote mark")])
def test_a_suggested_deletion_of_what_is_not_text_is_told(watch, run, said):
    without = (run[0], {key: value for key, value in run[1].items() if key != DELETED})
    _looked(watch, [[("Words ", {}), without, (" and more.", {})]])
    watch.document([[("Words ", {}), run, (" and more.", {})]])
    assert "suggested deletion of %s  in: Words" % said in watch().out


def _noted(watch, fake, text):
    watch.document([[("A claim", {}), (FOOTNOTE, {"footnote": "n1"}), (" in the text.", {})]])
    fake.files[DOC_ID]["footnotes"] = {"n1": [text]}


def test_a_footnotes_text_changed_is_told(watch, fake):
    _noted(watch, fake, " Jo Bloggs, A Made-Up Book, page 3.")
    assert watch().code == 0
    _noted(watch, fake, " Jo Bloggs, A Made-Up Book, page 5.")
    assert watch().out == _first_line("1 footnote changed") + (
        "== Footnotes ==\n"
        'changed, after "A claim": …Made-Up Book, page {-3.-}{+5.+}\n')
    assert watch().out == _first_line("nothing new")


def test_a_footnote_put_in_or_taken_out_is_told_with_its_text(watch, fake):
    watch.document(["A claim in the text."])
    assert watch().code == 0
    _noted(watch, fake, " Jo Bloggs.")
    out = watch().out
    assert '== Footnotes ==\nnew, after "A claim": Jo Bloggs.\n' in out and "footnote changed" in out
    watch.document(["A claim in the text."])
    assert '== Footnotes ==\ngone, after "A claim": Jo Bloggs.\n' in watch().out


def _pictured(source):
    return ["Before it.", [(PICTURE, {"source": source, "size": (220, 100)})], "After it."]


def test_a_picture_replaced_is_told_where_no_words_change(watch):
    _looked(watch, _pictured("https://img.example/one.png"))
    watch.document(_pictured("https://img.example/two.png"))
    assert watch().out == _first_line("2 pictures changed") + (
        "== Pictures ==\n"
        'new: picture 1, after "Before it."\n'
        'gone: picture 1, after "Before it."\n')
    watch.document(["Before it.", "After it."])
    assert 'gone: picture 1, after "Before it."' in watch().out


def test_a_comments_and_a_replys_words_edited_are_told_word_by_word(watch):
    _looked(watch, PLAIN, [_comment("c1", "Please check this date", replies=[_reply("r1", "I will")])])
    watch.comments([_comment("c1", "Please check that date", replies=[_reply("r1", "I did")])])
    assert watch().out == _first_line("1 comment edited, 1 reply edited") + (
        "== Comments ==\n"
        "comment c1 edited: Please check {-this-}{+that+} date\n"
        "reply r1 to comment c1 edited: I {-will-}{+did+}\n")


def test_a_comment_and_a_reply_deleted_are_told(watch):
    _looked(watch, PLAIN, [_comment("c1", "Please check this date", replies=[_reply("r1")]),
                           _comment("c2", "Another", replies=[_reply("r2", "Never mind")])])
    watch.comments([_comment("c2", "Another")])
    assert watch().out == _first_line("1 comment deleted, 1 reply deleted") + (
        "== Comments ==\n"
        "comment c1 deleted: Please check this date\n"
        "reply r2 to comment c2 deleted: Never mind\n")


@pytest.mark.parametrize("change", [
    lambda watch: watch.document([[("The first paragraph.", {DELETED: ["s1"]})]] + PLAIN[1:]),
    lambda watch: watch.comments([])])
def test_wait_returns_for_these_as_for_any_other_news(watch, change):
    _looked(watch, PLAIN, [_comment("c1")])
    watch.time.then[1] = lambda: change(watch)
    assert watch("--wait", "--every", "60", "--for", "600").code == 0
    assert watch.time.slept == [60]


def test_settle_waits_while_a_suggestion_still_grows(watch):
    _looked(watch, PLAIN)

    def strike(words, rest):
        return lambda: watch.document([[(words, {DELETED: ["s1"]}), (rest, {})]] + PLAIN[1:])

    watch.time.then = {1: strike("The", " first paragraph."), 2: strike("The first", " paragraph.")}
    result = watch("--wait", "--every", "60", "--for", "600", "--settle", "30")
    assert watch.time.slept == [60, 30, 30]
    assert result.out.count("suggested deletion") == 1 and '"The first"' in result.out


# --- snapshots from before -------------------------------------------------------------------

TOLD_UNKNOWN = (
    "watch-doc: the last look was made before watch-doc kept suggestions, footnotes, pictures and the "
    "words of comments: changes to those are told from this look on.\n")


def _without_details(watch):
    first, seen, text = watch.file.read_text(encoding="utf-8").split("\n", 2)
    kept = json.loads(seen)
    assert set(kept.pop("also")) == {"suggestions", "footnotes", "pictures", "said"}
    watch.file.write_text("\n".join([first, json.dumps(kept), text]), encoding="utf-8")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_snapshot_from_before_makes_nothing_new_and_says_what_it_did_not_keep(watch, fake):
    _noted(watch, fake, " Jo Bloggs.")
    watch.comments([_comment("c1", replies=[_reply("r1")])])
    assert watch().code == 0
    _without_details(watch)
    result = watch()
    assert result.out == _first_line("nothing new") and result.err == TOLD_UNKNOWN
    _noted(watch, fake, " Jo Blogs.")
    assert "1 footnote changed" in watch().out


def test_a_comment_deleted_since_a_snapshot_from_before_is_told_without_its_words(watch):
    _looked(watch, PLAIN, [_comment("c1")])
    _without_details(watch)
    watch.comments([])
    out = watch().out
    assert out.startswith(_first_line("1 comment deleted")) and "\ncomment c1 deleted\n" in out


@pytest.mark.parametrize("also", [[], {"suggestions": {}}, "words", {
    "suggestions": [], "footnotes": {}, "pictures": {}, "said": {}}])
def test_a_snapshot_whose_details_are_not_as_made_is_refused_and_left_alone(watch, also):
    _looked(watch, PLAIN)
    first, seen, text = watch.file.read_text(encoding="utf-8").split("\n", 2)
    held = "\n".join([first, json.dumps(dict(json.loads(seen), also=also)), text])
    watch.file.write_text(held, encoding="utf-8")
    result = watch()
    assert result.code == 2 and "not a snapshot made by this command" in result.err
    assert watch.file.read_text(encoding="utf-8") == held


def test_quotes_dollars_and_non_ascii_in_the_details_are_data(watch):
    words = 'It\'s "$HOME" `x` \\ café 🐿️'
    _looked(watch, PLAIN, [_comment("c1", "Before")])
    watch.document([[(words, {DELETED: ["s1"]}), (" stays.", {})]] + PLAIN[1:])
    watch.comments([_comment("c1", words)])
    out = watch().out
    assert 'suggested deletion of "%s"' % words in out and words.split()[-1] in out
    assert snapshot.read(watch.file.read_text(encoding="utf-8")).also["said"]["c1"] == words


def test_a_suggestion_over_two_paragraphs_keeps_their_words_apart(watch):
    # Seen at Google, 25 December 2026: one suggestion holds all that was typed in one go.
    _looked(watch, ["One.", "Two.", "Three."])
    watch.document([[("One.", {DELETED: ["s1"]})], [("Two", {DELETED: ["s1"]}), (".", {})], "Three."])
    assert 'suggested deletion of "One. / Two"  in: One.\n' in watch().out


STRUCK = [[("The first paragraph.", {DELETED: ["s1"]})]] + PLAIN[1:]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("settle", [(), ("--settle", "60")])
def test_a_wait_begun_from_a_snapshot_from_before_says_so_at_once_and_only_once(watch, settle):
    _looked(watch, PLAIN)
    _without_details(watch)
    result = watch("--wait", "--every", "60", "--for", "180", *settle)
    assert result.code == 6 and result.err == TOLD_UNKNOWN
    assert watch("--wait", "--every", "60", "--for", "60", *settle).err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("settle", [(), ("--settle", "60")])
def test_news_during_a_wait_begun_from_a_snapshot_from_before_is_told(watch, settle):
    _looked(watch, PLAIN)
    _without_details(watch)
    watch.time.then[1] = lambda: watch.document(STRUCK)
    result = watch("--wait", "--every", "60", "--for", "600", *settle)
    assert result.code == 0 and result.err == TOLD_UNKNOWN
    assert 'suggested deletion of "The first paragraph."' in result.out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_settling_wait_that_is_stopped_leaves_what_it_first_saw_for_the_next_run(watch):
    _looked(watch, PLAIN)
    _without_details(watch)
    text = watch.file.read_text(encoding="utf-8").split("\n", 2)[2]

    def stopped():
        raise KeyboardInterrupt

    watch.time.then = {1: lambda: watch.document(STRUCK), 2: stopped}
    assert watch("--wait", "--every", "60", "--for", "600", "--settle", "60").code == 130
    assert watch.file.read_text(encoding="utf-8").split("\n", 2)[2] == text
    result = watch()
    assert result.err == "" and "suggested deletion" in result.out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_dry_run_from_a_snapshot_from_before_says_so_once_and_saves_nothing(watch):
    _looked(watch, PLAIN)
    _without_details(watch)
    kept = watch.file.read_bytes()
    result = watch("--wait", "--every", "60", "--for", "180", "--settle", "60", "--dry-run")
    assert result.err == TOLD_UNKNOWN and watch.file.read_bytes() == kept


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_news_during_a_dry_run_that_waits_from_a_snapshot_from_before_is_told(watch):
    _looked(watch, PLAIN)
    _without_details(watch)
    watch.time.then[1] = lambda: watch.document(STRUCK)
    result = watch("--wait", "--every", "60", "--for", "600", "--dry-run")
    assert result.code == 0 and result.err == TOLD_UNKNOWN and "suggested deletion" in result.out

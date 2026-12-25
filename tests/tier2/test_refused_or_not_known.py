"""Every command that writes, when the write ends badly: "nothing was changed" only where Google
refused it, "may or may not" where nobody knows; and a change that was made is said to be, also when
it cannot be checked. A person told wrongly that nothing was changed makes the change twice."""
import json
import re

import pytest

from googledocstools import google
from tests.tier2.conftest import DOC_ID
from tests.tier2.test_check_doc_format import book

CHANGE = ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)
COMMENT = ("POST", "/drive/v3/files/%s/comments" % DOC_ID)
READ = ("GET", "/v1/documents/%s" % DOC_ID)
UPLOAD = ("POST", "/upload/drive/v3/files")
DENIED = re.compile(r"(?i)nothing (was|is) |was not (changed|shared|put)|could not be put in")

# Each command's fixture, a run of it that writes, and the call it writes with.
WRITES = [
    ("edit", (), CHANGE), ("put", ("--after", "first paragraph"), CHANGE),
    ("footnote", ("--after", "a phrase", "--text", "A note."), CHANGE),
    ("set_paragraph", (), CHANGE), ("set_text", (), CHANGE), ("doc_format", ("--fix",), CHANGE),
    ("insert", (), CHANGE), ("replace", (), CHANGE), ("insert", (), UPLOAD),
    ("comment", ("--add", "Hi", "--on", "the test squad"), COMMENT)]
NAMES = ["%s%s" % (fixture, " upload" if call is UPLOAD else "") for fixture, _, call in WRITES]


@pytest.fixture
def write(request):
    """Run the command under test, ready to write; and the call it writes with."""
    fixture, argv, call = request.param
    command = request.getfixturevalue(fixture)
    if fixture == "doc_format":
        command.document(book())
    return lambda: command(*argv), call


def _error(status):
    return status, {"error": {"code": status, "message": "Google's own words"}}


@pytest.mark.parametrize("write", WRITES, ids=NAMES, indirect=True)
@pytest.mark.parametrize("answer", [
    (503, b'{"error": {"code": 503, "message": "Google\'s own words"}}'), (502, b"<html>"),
    (408, b""), (200, b"not JSON"), (200, b'["not", "an", "object"]')],
    ids=["503", "502", "408", "200 not JSON", "200 a list"])
def test_an_answer_that_does_not_say_is_never_told_as_nothing_changed(write, fake, answer):
    run, call = write
    fake.instead[call] = lambda _: answer
    result = run()
    assert result.code == 4
    assert "may or may not" in result.err and str(answer[0]) in result.err
    told = result.err.replace("nothing was shared and the document was not changed", "")
    assert not DENIED.search(told)
    assert [each for each in fake.writes() if each == call] == [call]


@pytest.mark.parametrize("write", WRITES, ids=NAMES, indirect=True)
@pytest.mark.parametrize("status", [400, 403, 404, 429])
def test_a_refusal_is_told_as_one(write, fake, status):
    run, call = write
    fake.answers[call] = _error(status)
    result = run()
    assert result.code == 4 and "Google's own words" in result.err
    assert "may or may not" not in result.err and DENIED.search(result.err)


def test_the_second_write_of_a_footnote_not_known_says_that_its_text_may_be_there(footnote, fake):
    sent = []

    def second_lost(call):
        sent.append(call)
        status, answer = fake._answer(call)
        return (status, json.dumps(answer).encode()) if len(sent) == 1 else (504, b"")

    fake.instead[CHANGE] = second_lost
    result = footnote("--after", "a phrase", "--text", "A note.")
    assert result.code == 4 and len(sent) == 2
    assert "may now hold an empty footnote mark" in result.err
    assert "could not be put in" not in result.err


# --- the change was made, and cannot be checked ------------------------------------------------

CHECKED = [each for each in zip(WRITES, NAMES) if each[0][0] in (
    "edit", "put", "footnote", "set_paragraph", "set_text", "doc_format")]


@pytest.mark.parametrize("write", [each for each, _ in CHECKED], indirect=True,
                         ids=[name for _, name in CHECKED])
@pytest.mark.parametrize("outcome", [google.Unreachable("timed out"), (500, b"")],
                         ids=["no answer", "500"])
def test_a_change_made_that_cannot_be_checked_is_said_first_to_have_been_made(
        write, fake, outcome):
    run, _ = write

    def read(call):
        if fake.writes():
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        status, answer = fake._answer(call)
        return status, json.dumps(answer).encode()

    fake.instead[READ] = read
    result = run()
    assert result.code == 4
    assert re.match(r"[a-z-]+: The change was (made|suggested), but it could not be checked: ",
                    result.err)
    assert "reading the document again" in result.err
    assert "Do not run this again before you have looked at the document" in result.err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("write", WRITES, ids=NAMES, indirect=True)
def test_google_that_answered_is_not_said_to_be_out_of_reach(write, fake):
    run, call = write
    fake.answers[call] = _error(503)
    err = run().err
    assert "Google did not say whether it was done, while " in err and "503" in err
    assert "could not be reached" not in err

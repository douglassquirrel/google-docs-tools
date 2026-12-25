"""Every command stopped (Ctrl-C, TERM, a closed window) or broken by a fault nobody foresaw, before
its write, during it and after it: never a traceback, and always what is known of the document."""
import json
import re
import signal

import pytest

from tests.tier2.conftest import DOC_ID
from tests.tier2.test_check_doc_format import book
from tests.tier2.test_refused_or_not_known import CHANGE, CHECKED, DENIED, NAMES, READ, WRITES
from tests.tier2.test_tabs import READS

ENDINGS = [(signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)]
LOOKUP = ("GET", "/drive/v3/files/%s" % DOC_ID)
ALL = [each[:2] + (None,) for each in WRITES if each[2] is not WRITES[8][2]] + [
    each + (None,) for each in READS]


@pytest.fixture
def command(request):
    """Run the command under test; and the call it writes with."""
    fixture, argv, call = request.param
    run = request.getfixturevalue(fixture)
    if fixture == "doc_format":
        run.document(book())
    if argv == ("--list",):
        return lambda: run(DOC_ID, *argv, defaults=False), call
    return lambda: run(*argv), call


def _breaks(call):
    raise RuntimeError("an invented fault")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", ALL, ids=["%s %s" % (each[0], number) for number, each
                                              in enumerate(ALL)], indirect=True)
@pytest.mark.parametrize("number,code", ENDINGS)
def test_stopped_before_anything_is_written(command, fake, outside, number, code):
    fake.instead[LOOKUP] = outside(number)
    result = command[0]()
    assert result.code == code and fake.writes() == [] and result.out == ""
    if result.err.startswith("watch-doc"):
        assert result.err == "watch-doc: stopped; the snapshot of the last look is kept.\n"
    else:
        assert re.fullmatch(r"[a-z-]+: stopped while looking up the document\. "
                            r"Nothing was changed\.\n", result.err)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", ALL, ids=["%s %s" % (each[0], number) for number, each
                                              in enumerate(ALL)], indirect=True)
def test_a_fault_nobody_foresaw_before_anything_is_written(command, fake):
    fake.instead[LOOKUP] = _breaks
    result = command[0]()
    assert result.code == 5 and fake.writes() == []
    assert "a fault this command does not expect" in result.err
    assert "RuntimeError('an invented fault')" in result.err and "test_stopped.py" in result.err
    assert "Nothing was changed" in result.err


# A picture put in has tests of its own, of its sharing too (test_insert_picture.py).
OTHERS = [each for each in zip(WRITES, NAMES) if each[1] not in ("insert", "replace")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", [each for each, _ in OTHERS], indirect=True,
                         ids=[name for _, name in OTHERS])
@pytest.mark.parametrize("ending", ["stop", "fault"])
def test_ended_during_the_write(command, fake, outside, ending):
    run, call = command
    fake.instead[call] = outside(signal.SIGTERM) if ending == "stop" else _breaks
    result = run()
    assert result.code == (143 if ending == "stop" else 5)
    assert "may or may not" in result.err
    assert not DENIED.search(result.err.replace("nothing was shared and the document was not "
                                                "changed", ""))
    assert ("stopped" if ending == "stop" else "an invented fault") in result.err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", [each for each, _ in CHECKED], indirect=True,
                         ids=[name for _, name in CHECKED])
@pytest.mark.parametrize("ending", ["stop", "fault"])
def test_ended_during_the_check_after_the_write(command, fake, outside, ending):
    def read(call):
        if fake.writes():
            return (outside(signal.SIGTERM) if ending == "stop" else _breaks)(call)
        status, answer = fake._answer(call)
        return status, json.dumps(answer).encode()

    fake.instead[READ] = read
    result = command[0]()
    assert result.code == (143 if ending == "stop" else 5)
    assert re.search(r"The change was (made|suggested), but it was not checked", result.err)
    assert not DENIED.search(result.err)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("ending", ["stop", "fault"])
def test_ended_between_a_footnotes_two_writes_says_an_empty_mark_may_be_left(
        footnote, fake, outside, ending):
    sent = []

    def second_ended(call):
        sent.append(call)
        if len(sent) == 2:
            (outside(signal.SIGINT) if ending == "stop" else _breaks)(call)
        status, answer = fake._answer(call)
        return status, json.dumps(answer).encode()

    fake.instead[CHANGE] = second_ended
    result = footnote("--after", "a phrase", "--text", "A note.", "--remove", " [source: an article]")
    assert result.code == (130 if ending == "stop" else 5) and len(sent) == 2
    assert 'may now hold an empty footnote mark after "' in result.err
    assert "before running this again, which would put in a second" in result.err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_stop_while_the_sign_in_waits_for_the_browser_says_that_nothing_was_stored(
        sign_in, outside):
    sign_in.listen_error = None
    before = sign_in.path.read_text(encoding="utf-8")

    class Stopped:
        port = 51234

        def wait(self, timeout):
            outside(signal.SIGINT)(None)

        def close(self):
            pass

    sign_in.listen = lambda port: Stopped()
    result = sign_in()
    assert result.code == 130 and "Nothing was stored" in result.err
    assert sign_in.path.read_text(encoding="utf-8") == before

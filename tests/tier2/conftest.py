"""Running the commands' main() against the stand-in. From online-publishing-tools' tier 2
conftest (1 November 2026), for a document given by its id."""
import json
import signal
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import (
    ACCESS_TOKEN,
    CLIENT_ID,
    CLIENT_SECRET,
    NEW_REFRESH_TOKEN,
    REFRESH_TOKEN,
    SIGN_IN_CODE,
)

SECRETS = (CLIENT_SECRET, REFRESH_TOKEN, ACCESS_TOKEN, NEW_REFRESH_TOKEN, SIGN_IN_CODE)


class Result:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err


@pytest.fixture
def env():
    return {
        "GOOGLE_OAUTH_CLIENT_ID": CLIENT_ID,
        "GOOGLE_OAUTH_CLIENT_SECRET": CLIENT_SECRET,
        "GOOGLE_OAUTH_REFRESH_TOKEN": REFRESH_TOKEN,
    }


ENV_TEXT = (
    "# Secrets for tests. All invented.\n"
    "export GOOGLE_OAUTH_CLIENT_ID=''\n"
    "export GOOGLE_OAUTH_CLIENT_SECRET=''\n"
    "# From the one-time sign-in.\n"
    "export GOOGLE_OAUTH_REFRESH_TOKEN=''\n"
)
STATE = "state-for-tests"
VERIFIER = "verifier-for-tests-0123456789-0123456789-0123456789"
ACCOUNT = "tools-user@example.org"


class FakeListener:
    """Stands in for the listener on 127.0.0.1: gives the answer a test chose, at once."""

    def __init__(self, port):
        self.asked_port = port
        self.port = 51234
        self.answer = {"code": SIGN_IN_CODE, "state": STATE}
        self.waited = None
        self.closed = False

    def wait(self, timeout):
        self.waited = timeout
        return self.answer

    def close(self):
        self.closed = True


@pytest.fixture
def sign_in(fake, env, tmp_path, capsys):
    """Run google-sign-in. Every run is checked for secrets in what it printed."""
    from googledocstools import sign_in as module

    env_file = tmp_path / "secrets" / "env.sh"
    env_file.parent.mkdir()
    env_file.write_text(ENV_TEXT, encoding="utf-8")
    env_file.chmod(0o600)
    fake.account = ACCOUNT

    class Runner:
        path = env_file
        home = tmp_path / "home"  # an invented home folder, with no ~/.lobster-tools.conf at first
        answer = "unset"
        listen_error = None

        def listen(self, port):
            if self.listen_error is not None:
                raise self.listen_error
            listener = FakeListener(port)
            if self.answer != "unset":
                listener.answer = self.answer
            self.listeners.append(listener)
            return listener

        def __call__(self, *argv, defaults=True, environment=None):
            args = list(argv)
            if defaults:
                args = ["--account", ACCOUNT, "--env-file", str(env_file)] + args
            texts = iter([STATE, VERIFIER])
            code = module.main(
                args, env=env if environment is None else environment, send=fake,
                listen=self.listen, random_text=lambda: next(texts), home=str(self.home),
            )
            captured = capsys.readouterr()
            for secret in SECRETS:
                assert secret not in captured.out and secret not in captured.err
            assert "Traceback" not in captured.err
            return Result(code, captured.out, captured.err)

    runner = Runner()
    runner.listeners = []  # per run of the fixture, not shared by the class
    return runner


BOLD = {"bold": True}
FIXED_WITH_LINK = [
    ("Please forward this to a friend who might like it, and ", {}),
    ("tell us", {"link": {"url": "https://example.org/tell"}}), (" what you think.", {}),
]
DOC_ID = "a-document-id-for-tests"
DOC_NAME = "A draft for tests"


def doc_paragraphs():
    """An invented document with a title, headings, styled text, a rule and a link."""
    from tests.conftest import RULE, Styled

    return [
        Styled("TITLE", "A real subject"),
        "Provocative tips and events from the test squad",
        "Hi there, here is this week’s news.",
        Styled("HEADING_2", "Briefly…"),
        [("The main text, with a ", {}), ("bold", BOLD), (" word.", {})],
        RULE,
        Styled("HEADING_2", "Services"),
        list(FIXED_WITH_LINK),
        "Stay warm! -squirrel",
    ]


ALLOWED = "laura@example.org, Squirrel@Example.net"


@pytest.fixture
def comment(fake, env, tmp_path, capsys):
    """Run comment-doc against a document, Laura and Squirrel (invented) allowed."""
    from googledocstools import comment_doc

    fake.add_described(DOC_ID, DOC_NAME, ["root"], doc_paragraphs())
    home = tmp_path / "home"
    home.mkdir()
    settings = home / ".google-docs-tools.conf"
    settings.write_text("COMMENT_RECIPIENTS=%s\n" % ALLOWED, encoding="utf-8")

    def run(*argv, defaults=True, environment=None):
        args = list(argv)
        if defaults:
            args = [DOC_ID] + args
        code = comment_doc.main(
            args, env=env if environment is None else environment, send=fake,
            default_settings=str(settings))
        captured = capsys.readouterr()
        for secret in SECRETS:
            assert secret not in captured.out and secret not in captured.err
        assert "Traceback" not in captured.err
        return Result(code, captured.out, captured.err)

    def added():
        return fake.files[DOC_ID].get("comments", [])

    def document(paragraphs):
        fake.files[DOC_ID]["described"] = paragraphs

    run.added = added
    run.settings = settings
    run.document = document
    return run


@pytest.fixture
def read(fake, env, capsys):
    """Run read-doc against a document."""
    from googledocstools import read_doc

    fake.add_described(DOC_ID, DOC_NAME, ["root"], doc_paragraphs())

    def run(*argv, defaults=True, environment=None):
        args = list(argv)
        if defaults:
            args = [DOC_ID] + args
        code = read_doc.main(args, env=env if environment is None else environment, send=fake)
        captured = capsys.readouterr()
        for secret in SECRETS:
            assert secret not in captured.out and secret not in captured.err
        assert "Traceback" not in captured.err
        return Result(code, captured.out, captured.err)

    def document(paragraphs):
        fake.files[DOC_ID]["described"] = paragraphs

    run.document = document
    return run


class Time:
    """The clock for watch-doc: 19:40 UTC on 1 November 2026, moving on only when it waits. Each
    wait is recorded; then[N], if given, is called after the Nth wait (to change the document)."""

    def __init__(self):
        self.now = datetime(2026, 11, 1, 19, 40, tzinfo=timezone.utc)
        self.slept = []
        self.then = {}
        self.drift = 0  # seconds each reading of the clock moves it on, as a real look takes time

    def clock(self):
        self.now += timedelta(seconds=self.drift)
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)
        if len(self.slept) in self.then:
            self.then[len(self.slept)]()


@pytest.fixture
def watch(fake, env, tmp_path, capsys):
    """Run watch-doc against a document, with a snapshot of its own and the clock fixed."""
    from googledocstools import watch_doc

    fake.add_described(DOC_ID, DOC_NAME, ["root"], ["# unused"])
    file = tmp_path / "a look.snapshot"
    time = Time()
    home = tmp_path / "home"
    home.mkdir()
    settings = home / ".google-docs-tools.conf"

    def run(*argv, defaults=True, environment=None):
        args = list(argv)
        if defaults:
            args = [DOC_ID, "--snapshot", str(file)] + args
        code = watch_doc.main(
            args, env=env if environment is None else environment, send=fake,
            default_settings=str(settings), clock=time.clock, sleep=time.sleep)
        captured = capsys.readouterr()
        for secret in SECRETS:
            assert secret not in captured.out and secret not in captured.err
        assert "Traceback" not in captured.err
        return Result(code, captured.out, captured.err)

    def document(paragraphs):
        fake.files[DOC_ID]["described"] = paragraphs

    def comments(found):
        fake.files[DOC_ID]["comments"] = found

    run.document = document
    run.comments = comments
    run.time = time
    run.file = file
    run.settings = settings
    return run


UPLOADS = "uploads-folder"
PICTURE_URL = "https://img.example/new-picture.png"
PLACE = "[PICTURE HERE]"


def _picture_runner(module, fake, env, tmp_path, capsys, first):
    """Run insert-picture or replace-picture against a document held piece by piece, with an
    uploads folder in the settings, the clock fixed, and secrets looked for in every run."""
    from tests.conftest import FOLDER, invented_png

    fake.add(UPLOADS, "Uploads", FOLDER)
    home = tmp_path / "home"
    home.mkdir()
    settings = home / ".google-docs-tools.conf"
    settings.write_text("UPLOAD_FOLDER_ID=%s\n" % UPLOADS, encoding="utf-8")
    file = tmp_path / "a frame grab.png"
    file.write_bytes(invented_png(16, 12))

    def run(*argv, defaults=True, environment=None):
        args = list(argv)
        if defaults:
            args = [DOC_ID] + first(file) + args
        code = module.main(
            args, env=env if environment is None else environment, send=fake,
            default_settings=str(settings),
            clock=lambda: datetime(2026, 11, 2, 21, 50, tzinfo=timezone.utc),
            sleep=run.slept.append)
        captured = capsys.readouterr()
        lines = captured.err.splitlines(keepends=True)
        aside = [line for line in lines if ": sharing the uploaded copy" in line
                 or ": told to stop: " in line]
        result = Result(code, captured.out, "".join(line for line in lines if line not in aside))
        result.sharing = "".join(line for line in aside if ": sharing" in line)
        result.told = "".join(line for line in aside if ": told" in line)
        for secret in SECRETS:
            assert secret not in captured.out and secret not in captured.err
        assert "Traceback" not in captured.err
        return result

    def document(paragraphs):
        fake.add_document(DOC_ID, DOC_NAME, ["root"], paragraphs)

    run.slept = []
    run.file = file
    run.settings = settings
    run.document = document
    return run


@pytest.fixture
def insert(fake, env, tmp_path, capsys):
    """Run insert-picture: by default the invented PNG, in place of PLACE."""
    from googledocstools import insert_picture

    run = _picture_runner(insert_picture, fake, env, tmp_path, capsys,
                          lambda file: ["--at", PLACE, "--image-file", str(file)])
    run.document(["Words before.", PLACE, "Words after."])
    return run


@pytest.fixture
def replace(fake, env, tmp_path, capsys):
    """Run replace-picture: by default picture 2 of three, from the invented PNG."""
    from googledocstools import replace_picture
    from tests.conftest import PICTURE

    run = _picture_runner(replace_picture, fake, env, tmp_path, capsys,
                          lambda file: ["--picture", "picture:https://img.example/two.png@165xNone",
                                        "--image-file", str(file)])

    def picture(uri, width, link=None):
        look = {"picture": {"uri": uri, "width": width, "unit": "PT", "height": None}}
        if link:
            look["link"] = {"url": link}
        return [(PICTURE, look)]

    run.picture = picture
    run.document([
        "Before.",
        picture("https://img.example/one.png", 220),
        "Caption one.",
        picture("https://img.example/two.png", 165, "https://v.example/two"),
        "Caption two, under the second picture.",
        picture("https://img.example/three.png", 300),
        "After.",
    ])
    return run


def command_runner(module, fake, env, capsys, default_settings=None, first=()):
    """Run a command's main() against the stand-in: DOC_ID and `first` before the arguments
    unless defaults=False, secrets looked for in what it printed, and never a traceback."""

    def run(*argv, defaults=True, environment=None):
        args = list(argv)
        if defaults:
            args = [DOC_ID] + list(first) + args
        extra = {} if default_settings is None else {"default_settings": str(default_settings)}
        code = module.main(args, env=env if environment is None else environment, send=fake,
                           **extra)
        captured = capsys.readouterr()
        for secret in SECRETS:
            assert secret not in captured.out and secret not in captured.err
        assert "Traceback" not in captured.err
        return Result(code, captured.out, captured.err)

    def document(paragraphs):
        fake.files[DOC_ID]["described"] = paragraphs

    run.document = document
    return run


@pytest.fixture
def count(fake, env, capsys):
    """Run count-doc against a document."""
    from googledocstools import count_doc

    fake.add_described(DOC_ID, DOC_NAME, ["root"], ["Unused."])
    return command_runner(count_doc, fake, env, capsys)


@pytest.fixture
def typography(fake, env, tmp_path, capsys):
    """Run check-typography against a document, with a settings file of its own (empty at first)."""
    from googledocstools import check_typography

    fake.add_described(DOC_ID, DOC_NAME, ["root"], ["Unused."])
    settings = tmp_path / "home" / ".google-docs-tools.conf"
    settings.parent.mkdir()
    run = command_runner(check_typography, fake, env, capsys, default_settings=settings)
    run.settings = settings
    return run


@pytest.fixture
def edit(fake, env, tmp_path, capsys):
    """Run edit-doc against a document held piece by piece, with an edits file of its own."""
    import json

    from googledocstools import edit_doc

    fake.add_document(DOC_ID, DOC_NAME, ["root"], [
        "The quick fox jumps.",
        [("A ", {}), ("bold", {"bold": True}), (" word here.", {})],
    ])
    edits = tmp_path / "edits for chapter 1.json"
    run = command_runner(edit_doc, fake, env, capsys, first=[str(edits)])

    def write(listed):
        edits.write_text(json.dumps(listed, ensure_ascii=False), encoding="utf-8")

    write([{"id": "E1", "find": "quick", "replace": "slow"},
           {"find": "bold word", "replace": "strong word"}])
    run.edits = edits
    run.write = write
    run.document = lambda paragraphs: fake.add_document(DOC_ID, DOC_NAME, ["root"], paragraphs)
    return run


@pytest.fixture
def doc_format(fake, env, tmp_path, capsys):
    """Run check-doc-format against a document held piece by piece, with its named styles and
    page, and a format file of its own."""
    import json

    from googledocstools import check_doc_format
    from tests.tier1.test_doc_format import FORMAT, NAMED, PAGE

    file = tmp_path / "house format.json"
    file.write_text(json.dumps(FORMAT), encoding="utf-8")
    run = command_runner(check_doc_format, fake, env, capsys, first=["--format", str(file)])

    def document(paragraphs, page=PAGE):
        fake.add_document(DOC_ID, DOC_NAME, ["root"], paragraphs)
        fake.files[DOC_ID]["namedStyles"] = json.loads(json.dumps(NAMED))
        fake.files[DOC_ID]["documentStyle"] = json.loads(json.dumps(page))

    run.document = document
    run.file = file
    return run


@pytest.fixture
def put(fake, env, tmp_path, capsys):
    """Run insert-paragraphs against a document held piece by piece (a heading 2, a paragraph
    under it and a last one), with a file of new paragraphs of its own."""
    from googledocstools import insert_paragraphs
    from tests.conftest import Para

    content = tmp_path / "new paragraphs for chapter 1.md"
    content.write_text("### A new heading\n\nA plain paragraph with an *italic* word.\n\n"
                       "{A placeholder}\n\n- one\n- two\n", encoding="utf-8")
    run = command_runner(insert_paragraphs, fake, env, capsys, first=[str(content)])
    run.content = content
    run.document = lambda paragraphs: fake.add_document(DOC_ID, DOC_NAME, ["root"], paragraphs)
    run.document([Para("A heading", {"namedStyleType": "HEADING_2"}),
                  "The first paragraph under it.", "The end."])
    return run


@pytest.fixture
def footnote(fake, env, capsys):
    """Run insert-footnote against a document held piece by piece: two paragraphs, the second
    with a bracketed note after a phrase."""
    from googledocstools import insert_footnote

    run = command_runner(insert_footnote, fake, env, capsys)
    run.document = lambda paragraphs, footnotes=None: fake.add_document(
        DOC_ID, DOC_NAME, ["root"], paragraphs, footnotes=footnotes)
    run.document(["The first paragraph, with a quoted line.",
                  [("The second has ", {}), ("a phrase", {"bold": True}),
                   (" [source: an article] in it.", {})]])
    return run


@pytest.fixture
def set_paragraph(fake, env, tmp_path, capsys):
    """Run set-paragraph, to make the paragraph holding "long quotation" a block quote, against a
    document held piece by piece: that paragraph, a footnote's mark at its end, between two of
    body text. With a format file of its own."""
    import json

    from googledocstools import set_paragraph as module
    from tests.conftest import FOOTNOTE
    from tests.tier1.test_doc_format import NAMED, PAGE, QUOTE, QUOTED

    file = tmp_path / "the house's format.json"
    run = command_runner(module, fake, env, capsys, first=[
        "--words", "long quotation", "--as", "block_quote", "--format", str(file)])
    quote = [(QUOTE, {}), (FOOTNOTE, {"footnote": "n-1"})]

    def document(paragraphs=None):
        fake.add_document(DOC_ID, DOC_NAME, ["root"],
                          paragraphs or ["Body text.", quote, "More text."],
                          footnotes=None if paragraphs else {"n-1": "A note."})
        fake.files[DOC_ID]["namedStyles"] = json.loads(json.dumps(NAMED))
        fake.files[DOC_ID]["documentStyle"] = json.loads(json.dumps(PAGE))

    run.document = document
    run.format = lambda fmt: file.write_text(json.dumps(fmt), encoding="utf-8")
    run.document()
    run.format(QUOTED)
    return run


@pytest.fixture
def set_text(fake, env, tmp_path, capsys):
    """Run set-text, to underline two phrases, against a document held piece by piece: three
    paragraphs, the second ending in a footnote's mark, and a list of its own."""
    import json

    from googledocstools import set_text as module
    from tests.conftest import FOOTNOTE
    from tests.tier1.test_doc_format import QUOTE

    file = tmp_path / "phrases for chapter 1.json"
    run = command_runner(module, fake, env, capsys, first=[str(file), "--as", "underline"])

    def document(paragraphs, footnotes=None):
        fake.add_document(DOC_ID, DOC_NAME, ["root"], paragraphs, footnotes=footnotes)

    run.slept = []
    run.file = file
    run.document = document
    run.list = lambda listed: file.write_text(json.dumps(listed, ensure_ascii=False),
                                              encoding="utf-8")
    run.document(["The first paragraph, with a common pair.",
                  [(QUOTE, {}), (FOOTNOTE, {"footnote": "n-1"})],
                  "Another, with a common pair too."], {"n-1": "A note."})
    run.list([{"id": "U1", "find": "a common pair", "occurrence": 1}, {"find": "long quotation"}])
    return run


@pytest.fixture
def raw_answer():
    """A server on this machine that answers its one caller with exactly the bytes given, then
    hangs up: called with the bytes, it gives the address to ask."""
    import socket
    import threading

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(5)
    threads = []

    def answer(data):
        def serve():
            caller, _ = listener.accept()
            with caller:
                caller.settimeout(5)
                asked = b""
                while b"\r\n\r\n" not in asked:
                    asked += caller.recv(65536)
                head, body = asked.split(b"\r\n\r\n", 1)
                length = [int(line.split(b":")[1]) for line in head.split(b"\r\n")
                          if line.lower().startswith(b"content-length:")]
                while length and len(body) < length[0]:
                    body += caller.recv(65536)
                caller.sendall(data)

        threads.append(threading.Thread(target=serve, daemon=True))
        threads[-1].start()
        return "http://127.0.0.1:%d/x" % listener.getsockname()[1]

    yield answer
    for thread in threads:
        thread.join(5)
    listener.close()


@pytest.fixture
def cut_short(raw_answer):
    """The same, for an answer that promises 100 bytes and hangs up after 2."""
    return lambda status=200: raw_answer(
        b"HTTP/1.1 %d Said\r\nContent-Length: 100\r\n\r\n{}" % status)


@pytest.fixture
def outside():
    """outside(number): for fake.instead, a call during which this process is sent that signal, as
    kill or a closed Terminal window sends it; with then=fake, the call is answered after it. A
    signal the command does not take fails the test, and does not end the whole test run."""
    def untaken(number, frame):
        pytest.fail("ended by signal %d, saying nothing" % number)

    before = {each: signal.signal(each, untaken)
              for each in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT,
                           signal.SIGTSTP)}

    def sent(number, then=None):
        def instead(call):
            signal.raise_signal(number)
            if then is None:
                pytest.fail("signal %d was let pass" % number)
            status, answer = then._answer(call)
            return status, answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return instead

    yield sent
    for each, handler in before.items():
        signal.signal(each, handler)

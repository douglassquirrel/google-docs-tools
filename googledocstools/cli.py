"""What every command shares: the exit codes, stopping with a message, reading secrets, finding
a document by its id. From online-publishing-tools' cli.py (1 November 2026), without the weekly email."""
import argparse
import contextlib
import math
import os
import re
import sys
import traceback

from googledocstools import google
from googledocstools.settings import SettingsError, read_settings
from googledocstools.stopping import ToldToStop, held

OK, EXISTS, USAGE, SIGN_IN, GOOGLE, UNEXPECTED = 0, 1, 2, 3, 4, 5

# How to give a command the secrets (Settled 13): through lobster-tools' secrets and the set that
# holds them, or a secrets file sourced in the same command.
RUN_LINE = ("secrets run google -- COMMAND …   (lobster-tools' secrets, with the shared set google), "
            'or source a secrets file in the same command: set -a; . FILE; set +a')
SECRETS = ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REFRESH_TOKEN")
DEFAULT_SETTINGS = "~/.google-docs-tools.conf"
DOC_ID = re.compile(r"[A-Za-z0-9_-]{10,}")


class Stop(Exception):
    """End the run with this exit code and this message on stderr."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _positive(what):
    """An argparse type: a number of something, above 0."""

    def number(text):
        try:
            value = float(text)
        except ValueError:
            value = math.nan
        if not (value > 0 and math.isfinite(value)):
            raise argparse.ArgumentTypeError("%r is not a number of %s above 0" % (text, what))
        return value

    return number


seconds = _positive("seconds")
points = _positive("points")


class DocumentId(str):
    """A document's id; its tab is the id of the tab that the address it came from names, or None."""

    tab = None


def document_id(text):
    """An argparse type: a Google document's id, as it stands in the document's address between
    /d/ and /edit; the whole address is taken too, with the tab it names, if any."""
    match = re.search(r"/d/([A-Za-z0-9_-]+)", text)
    if match:
        found, tab = DocumentId(match.group(1)), re.search(r"[?&]tab=([^&#]+)", text)
        found.tab = tab.group(1) if tab else None
        return found
    if not DOC_ID.fullmatch(text):
        raise argparse.ArgumentTypeError(
            "%r is not a document id (letters, digits, - and _, as between /d/ and /edit in the "
            "document's address) or a document's address" % text)
    return DocumentId(text)


def secrets(env, names=SECRETS):
    """The named secrets from the environment, or stop, naming the first one missing."""
    for name in names:
        if name not in env:
            raise Stop(SIGN_IN, "%s is not set, so there is nothing to sign in to Google with. "
                       "Run the command so: %s" % (name, RUN_LINE))
        if not env[name]:
            raise Stop(SIGN_IN, "%s is empty: it has not been filled in yet. secrets check google "
                       "shows which names the shared set holds; the README's one-time set-up says "
                       "where each value comes from." % name)
    return [env[name] for name in names]


def settings_file(args, default_settings):
    """The settings from --settings or the default file, or stop if a named file is unreadable."""
    try:
        return read_settings(args.settings, default_settings)
    except SettingsError as error:
        raise Stop(USAGE, str(error))


def tell(text):
    """Write to standard error, whatever has become of it: a window that is gone must not end a run
    that still has something to put right."""
    with contextlib.suppress(OSError, ValueError, RuntimeError):
        sys.stderr.write(text)
        sys.stderr.flush()


class Progress:
    """How far a run has come, for what is said if it cannot go on, is stopped or breaks."""

    command = None  # its name
    step = "signing in"
    made = None  # once the change is in the document, how: "made" or "suggested"
    standing = "Nothing was changed."  # what is known of what this run writes
    stopped = None  # what is said if the run is stopped, where it is not the step and the standing

    def say(self, text):
        """One line on standard error while the run goes on."""
        tell("%s: %s\n" % (self.command, text))

    def writing(self, step, standing):
        """A write is about to be asked for: what will be known if no answer to it comes."""
        self.step, self.standing = step, standing

    def wrote(self, how, step):
        """The change is in the document; the step after it."""
        self.made, self.step = how, step
        self.standing = ("The change was %s, but it was not checked: look at the document before "
                         "running this again." % how)


def _where(fault):
    """The file and line where a fault came from, for whoever mends it."""
    last = traceback.extract_tb(fault.__traceback__)[-1]
    return "%s, line %d" % (os.path.basename(last.filename), last.lineno)


def run(command, parser, argv, go):
    """Run a command: go(args, progress) gives its exit code. Whatever else ends it, a refusal, a
    stop or a fault nobody foresaw, is told in plain words on standard error, with what is known of
    what it wrote."""
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return stop.code
    progress = Progress()
    progress.command = command
    with held() as stops:
        code, told = _ended(stops, progress, lambda: go(args, progress))
        if told:
            tell("%s: %s\n" % (command, told))
    return code


def _ended(stops, progress, go):
    """Run go() for its exit code; what is to be told if anything else ended it: (code, words)."""
    try:
        try:
            stops.heed()
            return go(), None
        finally:
            stops.hold()
    except Stop as stop:
        return stop.code, stop.message
    except (KeyboardInterrupt, ToldToStop) as stop:
        if isinstance(stop.__context__, Stop):  # it came while that was on its way here
            return stop.__context__.code, stop.__context__.message
        return getattr(stop, "exit_code", 130), progress.stopped or "stopped while %s. %s" % (
            progress.step, progress.standing)
    except Exception as fault:  # noqa: BLE001 (the last place where it can be told in words)
        return UNEXPECTED, "ended while %s on a fault this command does not expect (%r, %s). %s" % (
            progress.step, fault, _where(fault), progress.standing)


def no_answer(doing, error):
    """How a call is told of that got no answer, or none that says whether it was done."""
    if isinstance(error, google.Unsaid):
        return "Google did not say whether it was done, while %s: its answer was %s." % (doing, error)
    return "Google could not be reached while %s: %s." % (doing, error)


def unanswered(progress, error):
    """The Stop for a write that got no answer that says whether it was done."""
    return Stop(GOOGLE, "%s %s" % (no_answer(progress.step, error), progress.standing))


def failed_at(progress, error):
    """The Stop for a call to Google that failed at this step, saying first, where it was made, that
    the change was: whoever does not know that makes it twice."""
    if isinstance(error, google.Unreachable):
        told = no_answer(progress.step, error)
    else:
        told = "Google answered with an error while %s: %s." % (progress.step, said(error))
    if progress.made:
        told = ("The change was %s, but it could not be checked: %s Do not run this again before you "
                "have looked at the document." % (progress.made, told))
    return Stop(GOOGLE, told)


def sign_in(session, client_id, client_secret, refresh_token):
    """Trade the refresh token for an access token, or stop if Google refuses it."""
    try:
        session.refresh(client_id, client_secret, refresh_token)
    except google.SignInRefused as error:
        raise Stop(SIGN_IN, "Google refused the sign-in: %s. The stored token is no longer "
                   "accepted, or the client id or secret is wrong. Squirrel signs in again "
                   "with google-sign-in, then run this again." % error)


def the_document(session, doc_id, progress):
    """The Google Doc with this id: (its name, its link), or stop if there is no such document
    this account can see, it is in the bin, or it is not a Google Doc."""
    progress.step = "looking up the document"
    found = session.describe(doc_id)
    if found is None:
        raise Stop(UNEXPECTED, "Google has no document with the id %r that this account can see. "
                   "Check the id, and that the document is shared with the account the tools "
                   "sign in as." % doc_id)
    if found.get("trashed"):
        raise Stop(UNEXPECTED, "The document %r (id %r) is in the bin. Restore it first."
                   % (found.get("name"), doc_id))
    if found.get("mimeType") != google.DOC_TYPE:
        raise Stop(UNEXPECTED, "%r (id %r) is not a Google Doc (it is %s), so these tools cannot "
                   "read it." % (found.get("name"), doc_id, found.get("mimeType")))
    link = found.get("webViewLink") or "https://docs.google.com/document/d/%s/edit" % doc_id
    return found.get("name", ""), link


def _named_tab(described, document):
    """The title of the tab that the document's address names, in quotes; None if it names none that
    is there."""
    titles = {tab.id: tab.title for tab in described["tabs"]}
    return '"%s"' % titles[document.tab] if document.tab in titles else None


def in_first_tab(described, document):
    """Stop unless a command that writes may work in the document's first tab, the only one that
    these commands see: it is the only one, or the one the address names."""
    tabs = described["tabs"]
    if document.tab == tabs[0].id or (document.tab is None and len(tabs) == 1):
        return
    named = _named_tab(described, document)
    if document.tab is None:
        told = "does not say which is meant"
    elif named is None:
        told = "names a tab that is not in the document (%s)" % document.tab
    else:
        told = "names the tab %s" % named
    raise Stop(UNEXPECTED, 'The document %r has %d tab%s, and this command works only in the first, '
               '"%s". The address given %s. Nothing was changed. If the first tab is the one meant, '
               "give its address: https://docs.google.com/document/d/%s/edit?tab=%s" % (
                   described.get("title"), len(tabs), "" if len(tabs) == 1 else "s", tabs[0].title,
                   told, document, tabs[0].id))


def writable(described, document):
    """Stop unless the document read may be changed as it was read: in its first tab, and at a
    revision, without which Google would make the change whatever anyone has written meanwhile."""
    in_first_tab(described, document)
    if not described.get("revisionId"):
        raise Stop(UNEXPECTED, "Google gave no revision of the document %r, which it does only to an "
                   "account that may edit it, so a change could land in the wrong place. Nothing was "
                   "changed. Share the document with the account the tools sign in as, as an editor."
                   % described.get("title"))


def tab_read(command, described, document):
    """The line for standard error saying which tab a command that only reads has read; "" for a
    document with one."""
    tabs = described["tabs"]
    if len(tabs) == 1:
        return ""
    named = _named_tab(described, document)
    if document.tab in (None, tabs[0].id):
        instead = ""
    elif named is None:
        instead = ", and not %s, which the address names and is not there" % document.tab
    else:
        instead = ", and not %s, which the address names" % named
    return '%s: only the first tab of the document'"'"'s %d, "%s", was read%s.\n' % (
        command, len(tabs), tabs[0].title, instead)


def said(error):
    """Google's status and its own words for an error, without a full stop to double ours."""
    return "%d, %s" % (error.status, error.message.rstrip("."))

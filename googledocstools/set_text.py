"""set-text: words of a Google Doc, given exactly, underlined or made plain again, as suggestions for
its editors to accept or reject, or outright with --direct. Only the underline is set; the one
change is all or nothing, and only at the revision just read."""
import argparse
import os
import sys

from googledocstools import google
from googledocstools.cli import (
    GOOGLE,
    OK,
    UNEXPECTED,
    USAGE,
    Progress,
    Stop,
    document_id,
    said,
    seconds,
    secrets,
    sign_in,
    the_document,
)
from googledocstools.text_look import (
    ListError,
    PhraseProblems,
    locate,
    parse_list,
    report,
    requests,
    wrong_after,
)

COMMAND = "set-text"
ACCEPTED = "PREVIEW_SUGGESTIONS_ACCEPTED"
SHOWN = {"underline": "underlined", "plain": "plain"}


def _parser():
    parser = argparse.ArgumentParser(
        prog=COMMAND,
        description="Underline given words of a Google Doc, or make them plain again, as "
        "suggestions its editors accept or reject (or outright with --direct). The list is a JSON "
        'list of {"find": …}, exact text within one paragraph, with "in" (words of its paragraph, '
        'which must be in one paragraph only), "occurrence" (which match, from 1, in that '
        'paragraph, or else in the document) and "id" if wanted. Only the underline is set, with no '
        "link: never the text, and nothing else of its look. The whole list is checked before "
        "anything is changed, the change is all or nothing, and it is made only if the document is "
        "as it was when read.",
        epilog="The Google secrets are read from the environment: run the command through "
        "lobster-tools' secrets with the set that holds them (secrets run google -- COMMAND …), "
        "or source a secrets file in the same command."
        " Exit codes: 0 every phrase set and checked afterwards (with --dry-run: every one can be), "
        "or all so already; 2 bad arguments or list; 3 cannot sign in to Google; 4 Google could not "
        "be reached or answered with an error, or the document changed while this ran; 5 there is "
        "no such document, a phrase cannot be set (nothing is changed), or one is not so afterwards.",
    )
    parser.add_argument(
        "document", metavar="DOC", type=document_id,
        help="the document's id (between /d/ and /edit in its address), or its whole address")
    parser.add_argument("list", metavar="LIST", help="the list of phrases, a JSON list")
    parser.add_argument(
        "--as", dest="look", choices=("underline", "plain"), required=True,
        help="underline the phrases, or take their underline off")
    parser.add_argument(
        "--direct", action="store_true", help="set them outright instead of as suggestions")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="check every phrase and say where it is; change nothing")
    parser.add_argument(
        "--timeout", metavar="SECONDS", type=seconds, default=30,
        help="how long to wait for each answer from Google (default: 30)")
    return parser


def _phrases(path):
    """The phrases in the file, or stop naming every fault in it."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise Stop(USAGE, "The list %s could not be read: %s." % (path, error.strerror))
    try:
        return parse_list(data.decode("utf-8"))
    except UnicodeDecodeError:
        raise Stop(USAGE, "The list %s is not text in UTF-8." % path)
    except ListError as error:
        raise Stop(USAGE, "The list %s cannot be used:\n%s" % (
            path, "\n".join("  " + problem for problem in error.problems)))


def _counted(number):
    return "%d phrase%s" % (number, "" if number == 1 else "s")


def _change(session, args, described, made, progress):
    """Send the one change; stop with what is known if it fails."""
    progress.step = "changing the document"
    try:
        session.change_document(args.document, made, described.get("revisionId"),
                                suggest=not args.direct)
    except google.Unreachable as error:
        raise Stop(GOOGLE, "Google could not be reached while changing the document: %s. The "
                   "phrases may or may not have been set: look at the document (read-doc "
                   "--underlines, or its suggestions) before running this again." % error)
    except google.Answered as error:
        if "revision" in error.message.lower():
            raise Stop(GOOGLE, "The document changed while set-text was reading it, so nothing was "
                       "changed. Run it again.")
        raise Stop(GOOGLE, "Google answered with an error while changing the document: %s; "
                   "nothing was changed." % said(error))


def _run(args, env, send, out):
    phrases = _phrases(args.list)
    client_id, client_secret, refresh_token = secrets(env)
    session = google.Google(send, args.timeout)
    progress = Progress()
    underline, shown = args.look == "underline", SHOWN[args.look]
    done = "made " + shown if args.direct else "suggested"
    try:
        sign_in(session, client_id, client_secret, refresh_token)
        the_document(session, args.document, progress)
        progress.step = "reading the document"
        described = session.document(args.document)
        try:
            placed = locate(described, phrases, underline)
        except PhraseProblems as error:
            raise Stop(UNEXPECTED, "%d of the %s cannot be set, so nothing was changed:\n%s" % (
                len(error.problems), _counted(len(phrases)),
                "\n".join("  " + problem for problem in error.problems)))
        made = requests(placed, underline)
        wrong = []
        if made and not args.dry_run:
            _change(session, args, described, made, progress)
            progress.step = "reading the document again, to check it"
            wrong = wrong_after(session.document(args.document, ACCEPTED), placed, underline)
    except google.Unreachable as error:
        raise Stop(GOOGLE, "Google could not be reached while %s: %s." % (progress.step, error))
    except google.Answered as error:
        raise Stop(GOOGLE, "Google answered with an error while %s: %s."
                   % (progress.step, said(error)))
    for one in placed:
        out.write("%s %s%s%s\n" % (
            report(one), "would be " if args.dry_run and not one.already else "",
            "already " + shown if one.already else done,
            ", but NOT so in the document afterwards" if one in wrong else ""))
    if wrong:
        raise Stop(UNEXPECTED, "%d of the %s %s not as expected: look at the document before "
                   "running this again." % (len(wrong), _counted(len(placed)),
                                            "is" if len(wrong) == 1 else "are"))
    if not made:
        out.write("Every phrase is already %s; nothing changed.\n" % shown)
    elif args.dry_run:
        out.write("%s checked; nothing changed (--dry-run).\n" % _counted(len(placed)))
    else:
        already = len(placed) - len(made)
        out.write("%s %s%s; each is so%s.\n" % (
            _counted(len(made)), done if args.direct else "suggested as " + shown,
            ", %d already so" % already if already else "",
            "" if args.direct else " once accepted"))
    return OK


def main(argv, env=None, send=None):
    """Run the command; the exit code."""
    env = os.environ if env is None else env
    send = google.https_send if send is None else send
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return stop.code
    try:
        return _run(args, env, send, sys.stdout)
    except Stop as stop:
        sys.stderr.write("%s: %s\n" % (COMMAND, stop.message))
        return stop.code

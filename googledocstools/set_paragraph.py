"""set-paragraph: one paragraph of a Google Doc, named by its words, made a block quote or body text
again, in the terms of the caller's own format file (check-doc-format's), as a suggestion for the
document's editors to accept or reject, or outright with --direct. Formatting only."""
import argparse
import os
import sys

from googledocstools import google
from googledocstools.check_doc_format import format_in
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
from googledocstools.doc_format import warning
from googledocstools.paragraph_format import ParagraphProblem, chosen, listed, settings

COMMAND = "set-paragraph"
ACCEPTED = "PREVIEW_SUGGESTIONS_ACCEPTED"
SHOWN = {"block_quote": "a block quote", "body": "body text"}


def _parser():
    parser = argparse.ArgumentParser(
        prog=COMMAND,
        description="Make one paragraph of a Google Doc, named by some of its words, a block quote, "
        "or body text again, as a suggestion its editors accept or reject (or outright with "
        "--direct). What is set is what the format file's block_quote or body part says and the "
        "paragraph does not have: its font, size, line spacing and indents, never a character "
        "of its text, a footnote's mark, bold or italic, and never another paragraph.",
        epilog="The Google secrets are read from the environment: run the command through "
        "lobster-tools' secrets with the set that holds them (secrets run google -- COMMAND …), "
        "or source a secrets file in the same command."
        " Exit codes: 0 the paragraph set and checked afterwards (with --dry-run: it can be), or "
        "it had the format already; 2 bad arguments or format file; 3 cannot sign in to Google; "
        "4 Google could not be reached or answered with an error, or the document changed while "
        "this ran; 5 there is no such document, the words are not in it exactly once (or touch a "
        "pending suggestion), the paragraph is not body text, or it does not have the format "
        "afterwards.",
    )
    parser.add_argument(
        "document", metavar="DOC", type=document_id,
        help="the document's id (between /d/ and /edit in its address), or its whole address")
    parser.add_argument(
        "--words", metavar="WORDS", required=True,
        help="words of the paragraph, which must be in the document exactly once")
    parser.add_argument(
        "--as", dest="part", choices=("block_quote", "body"), required=True,
        help="what to make it: the format file's part of that name")
    parser.add_argument(
        "--format", metavar="FILE", required=True,
        help="the house format, a JSON file (see check-doc-format.example.json)")
    parser.add_argument(
        "--direct", action="store_true", help="set it outright instead of as a suggestion")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="check everything and say what would be set; change nothing")
    parser.add_argument(
        "--timeout", metavar="SECONDS", type=seconds, default=30,
        help="how long to wait for each answer from Google (default: 30)")
    return parser


def _checked(args):
    """The house format, once every argument is checked and it says enough; or stop."""
    if not args.words.strip():
        raise Stop(USAGE, "--words needs some words of the paragraph.")
    if "\n" in args.words or "\r" in args.words:
        raise Stop(USAGE, "--words: the words must lie within one paragraph, with no line break.")
    fmt = format_in(args.format)
    if args.part not in fmt:
        raise Stop(USAGE, "The format file %s has no %s part." % (args.format, args.part))
    if not set(fmt[args.part]) - {"paragraphs"}:
        raise Stop(USAGE, "The format file %s's %s part sets nothing." % (args.format, args.part))
    if args.part == "body":
        unsaid = sorted(set(fmt.get("block_quote", {})) - {"paragraphs"} - set(fmt["body"]))
        if unsaid:
            raise Stop(USAGE, "The format file %s's body part does not say %s, which its "
                       "block_quote part sets: the block quote's own would stay. Add it to the "
                       "body part (0 for no indent)." % (args.format, ", ".join(unsaid)))
    return fmt


def _change(session, args, described, requests, progress):
    """Send the one change; stop with what is known if it fails."""
    progress.step = "changing the document"
    try:
        session.change_document(args.document, requests, described.get("revisionId"),
                                suggest=not args.direct)
    except google.Unreachable as error:
        raise Stop(GOOGLE, "Google could not be reached while changing the document: %s. The "
                   "paragraph may or may not have been set: look at it (or run this with "
                   "--dry-run) before running it again." % error)
    except google.Answered as error:
        if "revision" in error.message.lower():
            raise Stop(GOOGLE, "The document changed while set-paragraph was reading it, so "
                       "nothing was changed. Run it again.")
        raise Stop(GOOGLE, "Google answered with an error while changing the document: %s; "
                   "nothing was changed." % said(error))


def _check_after(args, described, fmt, before):
    """Stop unless the paragraph, read again, has the format and the text and marks it had."""
    done = "set" if args.direct else "suggested"
    try:
        after = chosen(described, args.words)
    except ParagraphProblem as error:
        raise Stop(UNEXPECTED, "The change was %s, but the paragraph cannot be found again to check "
                   "it: %s" % (done, error))
    if (after.text, after.marks) != (before.text, before.marks):
        raise Stop(UNEXPECTED, "The change was %s, but the paragraph's text or footnote marks are "
                   "not what they were; someone may have edited it meanwhile. Look at it." % done)
    missing, _ = settings(described, after, fmt, args.part)
    if missing:
        raise Stop(UNEXPECTED, "The change was %s, but the paragraph, read again, does not have "
                   "the format: not %s." % (done, ", ".join(missing)))


def _listing(args, fmt, before):
    """A line when check-doc-format would take the paragraph for the other kind, or none."""
    in_list = listed(before.text, fmt)
    if args.part == "block_quote" and not in_list:
        return ("The format file does not list this paragraph's opening words under block_quote, "
                "so check-doc-format would take it for body text: add them.\n")
    if args.part == "body" and in_list:
        return ("The format file still lists this paragraph's opening words under block_quote, so "
                "check-doc-format would take it for a block quote: take them out.\n")
    return ""


def _run(args, env, send, out):
    fmt = _checked(args)
    client_id, client_secret, refresh_token = secrets(env)
    session = google.Google(send, args.timeout)
    progress = Progress()
    shown = SHOWN[args.part]
    try:
        sign_in(session, client_id, client_secret, refresh_token)
        name, _ = the_document(session, args.document, progress)
        progress.step = "reading the document"
        described = session.document(args.document)
        try:
            found = chosen(described, args.words)
        except ParagraphProblem as error:
            raise Stop(UNEXPECTED, "%s Nothing was changed." % error)
        out.write("Document: %s\nParagraph: %s\n" % (name, found.beginning))
        wanted, requests = settings(described, found, fmt, args.part)
        if not requests:
            out.write("Already %s, as the format says; nothing changed.\n" % shown)
        elif args.dry_run:
            out.write("Would set: %s\nWould be %s %s; nothing changed (--dry-run).\n" % (
                ", ".join(wanted), "made" if args.direct else "suggested as", shown))
        else:
            _change(session, args, described, requests, progress)
            progress.step = "reading the document again, to check it"
            _check_after(args, session.document(args.document, ACCEPTED), fmt, found)
            out.write("Set: %s\n%s\n" % (", ".join(wanted), (
                "Made %s; the paragraph has the format." if args.direct else
                "Suggested as %s; once accepted, the paragraph has the format.") % shown))
    except google.Unreachable as error:
        raise Stop(GOOGLE, "Google could not be reached while %s: %s." % (progress.step, error))
    except google.Answered as error:
        raise Stop(GOOGLE, "Google answered with an error while %s: %s."
                   % (progress.step, said(error)))
    out.write(_listing(args, fmt, found) + (warning(fmt) if args.part == "block_quote" else ""))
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

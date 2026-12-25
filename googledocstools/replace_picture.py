"""replace-picture: list a Google Doc's pictures, or put a new picture in place of one, keeping its
link, its width and whatever is around it. It changes that one picture and nothing else.

Taken out and put in, in one change, since Google's own replaceImage crops the new picture to the
old one's shape (online-publishing-tools, 2 November 2026). PLAN.md has the steps.
"""
import argparse
import datetime
import os
import re
import sys
import time

from googledocstools import google
from googledocstools.cli import (
    GOOGLE,
    OK,
    UNEXPECTED,
    USAGE,
    Stop,
    document_id,
    points,
    run,
    said,
    seconds,
    secrets,
    sign_in,
    tab_read,
    the_document,
    writable,
)
from googledocstools.document import picture_ids, picture_places, picture_widths, replacing
from googledocstools.notes import beginning
from googledocstools.putting import (
    add_source_arguments,
    check_folder,
    described_picture,
    put_in,
    source,
    upload_name,
)

COMMAND = "replace-picture"


def _picture(text):
    """An argparse type: a picture's id as --list prints it, or its number, 1 or more."""
    if re.fullmatch("[0-9]+", text) and int(text) >= 1:
        return int(text)
    if not re.fullmatch(r"[A-Za-z]\S*", text):
        raise argparse.ArgumentTypeError(
            "%r is neither a picture's id, as --list prints it, nor its number, 1 or more" % text)
    return text


def _parser():
    parser = argparse.ArgumentParser(
        prog=COMMAND,
        description="List a Google Doc's pictures, or put a new picture in place of one of them, "
        "keeping its link and its width and everything around it, the caption under it "
        "included. It changes that one picture and nothing else.",
        epilog="Pictures are numbered from 1 in the order they come in the document, and have an id that "
        "stays theirs when others are put in or taken out: --list prints both. From a file, the new "
        "picture is uploaded into the folder (--folder, or the "
        "setting UPLOAD_FOLDER_ID), shared with anyone who has the link only while it goes in, "
        "then unshared and kept there; if the sharing cannot be taken back the run fails, saying "
        "so: open the copy in Drive, Share, General access, Restricted. From an address, Google "
        "fetches it and nothing is uploaded. The Google secrets are read from the environment: "
        "run the command through lobster-tools' secrets with the set that holds them (secrets run "
        "google -- COMMAND …), or source a secrets file in the same command."
        " "
        "Exit codes: 0 listed or replaced (or, with --dry-run, checked); 2 bad arguments, "
        "settings or picture file, or no folder; 3 cannot sign in to Google; 4 Google could not "
        "be reached or answered with an error (a picture it cannot fetch, the document changed "
        "meanwhile), or the sharing could not be taken back; 5 there is no such document, "
        "folder or picture, or a number was given among several pictures (the message gives the id), or "
        "Google does not say the old picture's width and --width is not "
        "given.",
    )
    parser.add_argument(
        "document", metavar="DOC", type=document_id,
        help="the document's id (between /d/ and /edit in its address), or its whole address")
    parser.add_argument(
        "--list", action="store_true",
        help="print the pictures, numbered, with their width, address, link and the text after")
    parser.add_argument(
        "--picture", metavar="ID", type=_picture,
        help="the picture to replace: its id, as --list prints it (kix.…), or 1 for an only picture")
    add_source_arguments(parser)
    parser.add_argument(
        "--width", metavar="POINTS", type=points,
        help="the new picture's width in points (default: the old one's)")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="check everything and say which picture would go; upload, share and change nothing")
    parser.add_argument(
        "--timeout", metavar="SECONDS", type=seconds, default=30,
        help="how long to wait for each answer from Google (default: 30)")
    return parser


def _flags(args):
    """Stop unless the flags go together: --list alone, or --picture with a picture to put in."""
    if args.list:
        for flag, given in (("--picture", args.picture), ("--image-file", args.image_file),
                            ("--image-url", args.image_url), ("--width", args.width),
                            ("--folder", args.folder), ("--dry-run", args.dry_run or None)):
            if given is not None:
                raise Stop(USAGE, "--list goes alone: %s is for replacing a picture, with "
                           "--picture ID." % flag)
    elif args.picture is None:
        raise Stop(USAGE, "Give --list to see the pictures, or --picture ID to replace one.")


def _about(width, place):
    """What is said of a picture: its width, where it came from, its link, the text after it."""
    parts = ["%g pt wide" % width if width is not None else "width not given"]
    if place.source:
        parts.append("from %s" % place.source)
    if place.link:
        parts.append("linked to %s" % place.link)
    if place.after.strip():
        parts.append('then "%s"' % beginning(place.after))
    return parts


def _chosen(picture, ids, places, widths, name):
    """The number of the picture to replace, from its id, or from its number where it is the only one;
    or stop: a number alone is no proof of which picture was meant, since one put in or taken out
    above it changes it."""
    counted = "%d picture%s" % (len(ids), "" if len(ids) == 1 else "s")
    if isinstance(picture, int):
        if picture > len(ids):
            raise Stop(UNEXPECTED, "The document %r has %s, so there is no picture %d: "
                       "replace-picture DOC --list lists them. Nothing was changed." % (
                           name, counted, picture))
        if len(ids) > 1:
            raise Stop(UNEXPECTED, "The document %r has %s, and a number changes when one is put in "
                       "or taken out above it. Nothing was changed. Picture %d is now the one %s. If "
                       "that is the one meant, give its id: --picture %s" % (
                           name, counted, picture, ", ".join(
                               _about(widths[picture - 1], places[picture - 1])), ids[picture - 1]))
        return picture
    if ids.count(picture) != 1:
        raise Stop(UNEXPECTED, "The document %r has %s picture%s with the id %s: replace-picture DOC "
                   "--list lists them. Nothing was changed." % (
                       name, ids.count(picture) or "no", "s" if ids.count(picture) else "", picture))
    return ids.index(picture) + 1


def _read(args, env, send, folder, progress):
    """Sign in, look up the document (and the folder), read it: (session, name, link, described)."""
    client_id, client_secret, refresh_token = secrets(env)
    session = google.Google(send, args.timeout)
    try:
        sign_in(session, client_id, client_secret, refresh_token)
        name, link = the_document(session, args.document, progress)
        if folder is not None:
            progress.step = "looking up the folder"
            check_folder(session, folder, progress)
        progress.step = "reading the document"
        return session, name, link, session.document(args.document)
    except google.Unreachable as error:
        raise Stop(GOOGLE, "Google could not be reached while %s: %s. Nothing was changed."
                   % (progress.step, error))
    except google.Answered as error:
        raise Stop(GOOGLE, "Google answered with an error while %s: %s. Nothing was changed."
                   % (progress.step, said(error)))


def _run(args, env, send, default_settings, out, clock, sleep, progress):
    _flags(args)
    found = None if args.list else source(args, default_settings)
    session, name, link, described = _read(args, env, send, found and found.folder, progress)
    if args.list:
        sys.stderr.write(tab_read(COMMAND, described, args.document))
    else:
        writable(described, args.document)
    places, widths = picture_places(described), picture_widths(described)
    if args.list:
        lines = ["%d picture%s in %s" % (len(places), "" if len(places) == 1 else "s", name)
                 if places else "No pictures in %s" % name]
        lines += ["%d. %s, id %s" % (number, ", ".join(_about(width, place)), each)
                  for number, (place, width, each) in enumerate(
                      zip(places, widths, picture_ids(described)), start=1)]
        out.write("\n".join(lines) + "\n")
        return OK
    number = _chosen(args.picture, picture_ids(described), places, widths, name)
    place, old_width = places[number - 1], widths[number - 1]
    width = args.width if args.width is not None else old_width
    if width is None:
        raise Stop(UNEXPECTED, "Google does not say how wide picture %d is, so give --width "
                   "POINTS. Nothing was changed." % number)
    gone = "picture %d, %s" % (number, ", ".join(_about(None, place)[1:]))
    copy_name = upload_name(name, clock, found.path) if found.path else None
    details = "Width: %g pt\n" % width + ("Picture link: %s\n" % place.link if place.link else "")
    lines = "Document: %s\nLink: %s\n%s: %s\nPicture: %s\n" % (
        name, link, "Would replace" if args.dry_run else "Replaced", gone,
        described_picture(found))
    if args.dry_run:
        upload = "Would upload: %s, into the folder %s, shared only while it goes in\n" % (
            copy_name, found.folder) if found.path else ""
        out.write("Dry run: nothing was uploaded, shared or changed.\n" + lines + upload + details)
        return OK
    kept = put_in(session, found, args.document, name, link,
                  lambda uri: replacing(place.index, uri, width, place.link or None),
                  described["revisionId"], copy_name, sleep, progress)
    progress.standing = "The picture is in the document."
    out.write(lines + kept + details)
    return OK


def main(argv, env=None, send=None, default_settings=None, clock=None, sleep=None):
    """Run the command; the exit code. clock() is the time now, with its time zone; sleep(n)
    waits n seconds."""
    clock = (lambda: datetime.datetime.now(datetime.timezone.utc)) if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    env = os.environ if env is None else env
    send = google.https_send if send is None else send
    if default_settings is None:
        default_settings = os.path.join(os.path.expanduser("~"), ".google-docs-tools.conf")
    return run(COMMAND, _parser(), argv,
               lambda args, progress: _run(args, env, send, default_settings, sys.stdout, clock, sleep, progress))

"""What insert-picture and replace-picture share: where the picture comes from, the folder an
uploaded copy goes into, and the one change made with that copy shared only while it goes in.

The writes here are the ones CLAUDE.md non-negotiable 1 allows: the upload into the named folder,
sharing that one copy with anyone as a reader, the one change to the document, and taking the
sharing back. Nothing is deleted or binned.
"""
import argparse
import datetime
import os
import re
import unicodedata
from collections import namedtuple

from googledocstools import google
from googledocstools.cli import (
    GOOGLE,
    UNEXPECTED,
    USAGE,
    Stop,
    no_answer,
    said,
    settings_file,
    unanswered,
)
from googledocstools.picture_file import NotAPicture, read_picture
from googledocstools.stopping import ToldToStop, held

LONGEST = 2000  # Google takes a picture's address, or a link, of at most 2 kB
WAITS = (1, 2, 5, 10, 20)  # seconds between the tries to take the sharing back
FOLDER_SETTING = "UPLOAD_FOLDER_ID"
DRIVE_PICTURE = "https://drive.google.com/uc?id=%s"
RESTRICT = "open it in Drive, choose Share, and set General access to Restricted"
UNSHARE = ("Open it in Drive, choose Share, and set General access to Restricted, so that only "
           "the people it was shared with by name can see it.")

# Where the picture comes from: an address Google fetches, or a picture read from a file, to be
# uploaded into folder.
Source = namedtuple("Source", "url picture path folder")
# An uploaded copy: its id, its link (or where it is), and its name and folder as printed.
Copy = namedtuple("Copy", "id link kept")


def link_address(text):
    """An argparse type: a web address to link the picture to."""
    if not re.fullmatch(r"https?://\S+", text) or len(text) > LONGEST or any(
            unicodedata.category(each) == "Cc" for each in text):
        raise argparse.ArgumentTypeError(
            "%r is not one web address that starts http:// or https://, with no space, of at most "
            "%d characters" % (text, LONGEST))
    return text


def add_source_arguments(parser):
    """The flags that say where the picture comes from, and the upload folder's."""
    parser.add_argument(
        "--image-file", metavar="FILE",
        help="a PNG, JPEG or GIF on this machine: uploaded into the folder, shared only while "
        "it goes in, then kept there unshared")
    parser.add_argument(
        "--image-url", metavar="URL",
        help="the picture's public https address instead; Google fetches it, nothing is uploaded")
    parser.add_argument(
        "--folder", metavar="ID",
        help="the Drive folder an uploaded copy goes into (setting %s)" % FOLDER_SETTING)
    parser.add_argument(
        "--settings", metavar="FILE",
        help="the settings file (default: ~/.google-docs-tools.conf, if it exists)")


def source(args, default_settings):
    """Where the picture comes from, checked before Google is asked anything; or stop."""
    if (args.image_file is None) == (args.image_url is None):
        raise Stop(USAGE, "Give the picture as --image-file FILE or as --image-url ADDRESS, one of "
                   "them and not both.")
    if args.image_url is not None:
        if not re.fullmatch(r"https://\S+", args.image_url) or len(args.image_url) > LONGEST:
            raise Stop(USAGE, "--image-url %r must be one public address that starts https://, "
                       "with no spaces, of at most %d characters." % (args.image_url, LONGEST))
        return Source(args.image_url, None, None, None)
    try:
        picture = read_picture(args.image_file)
    except NotAPicture as error:
        raise Stop(USAGE, "--image-file: %s Nothing was changed." % error)
    folder = args.folder or settings_file(args, default_settings).get(FOLDER_SETTING)
    if not folder:
        raise Stop(USAGE, "A picture from a file is uploaded into a Drive folder first, and none "
                   "is named: give --folder ID, or the setting %s in the settings file. Nothing "
                   "was changed." % FOLDER_SETTING)
    return Source(None, picture, args.image_file, folder)


def check_folder(session, folder, progress):
    """Stop unless the upload folder is a folder this account can see, not in the bin, and not
    itself open to more than people by name: a file takes over the sharing of its folder."""
    found = session.describe(folder)
    if found is None or found.get("trashed") or found.get("mimeType") != google.FOLDER_TYPE:
        raise Stop(UNEXPECTED, "The upload folder %r is not a folder this account can see, or it "
                   "is in the bin. Check the folder's id (between /folders/ and the end of its "
                   "address), and that it is shared with the account the tools sign in as. "
                   "Nothing was changed." % folder)
    try:
        kinds = {each.get("type") for each in session.sharings(folder)}
    except google.Answered as error:
        if error.limited or error.status not in (403, 404):  # no refusal to say: nobody knows
            raise
        progress.say("how the upload folder is shared could not be seen by this account. A copy is open to "
                     "whoever its folder is open to: look at it once (%s)."
                     % (found.get("webViewLink") or folder))
        return
    for kind, who in (("anyone", "anyone with the link"), ("domain", "a whole organisation")):
        if kind in kinds:
            raise Stop(UNEXPECTED, "The upload folder %r is itself open to %s, and so would be every "
                       "copy in it, whatever this command did. In Drive, set the folder's General "
                       "access to Restricted, or give another folder. Nothing was changed."
                       % (folder, who))


def upload_name(name, clock, path):
    """What the uploaded copy is called: after the document, the time and the file."""
    when = clock().astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return "picture for %s, %s, %s" % (name, when, os.path.basename(path))


def described_picture(found):
    """How the picture is named in what is printed."""
    if found.url is not None:
        return found.url
    return "%s (%s, %d x %d pixels)" % (found.path, found.picture.kind, found.picture.width,
                                        found.picture.height)


def _changed_meanwhile(error):
    return error.status == 400 and "revision" in error.message.lower()


def _change(session, document, name, link, requests, revision, progress):
    """Make the one change; or stop, saying whether it may have been made."""
    progress.writing("putting the picture in", "The picture may or may not be in the document: look "
                     "at it (%s) before running this again." % link)
    try:
        session.change_document(document, requests, revision)
    except google.Unreachable as error:
        raise unanswered(progress, error)
    except google.Answered as error:
        if _changed_meanwhile(error):
            raise Stop(GOOGLE, "The document %r was changed by someone while this ran, so the "
                       "picture was not put in (Google: %s). Nothing was written to the document. "
                       "Look at it, then run this again." % (name, error.message))
        raise Stop(GOOGLE, "Google answered with an error while putting the picture in: %s. "
                   "Nothing was written to the document. Google has to be able to fetch the "
                   "picture itself, and takes only a PNG, JPEG or GIF." % said(error))




def _upload(session, found, copy_name, progress):
    """Upload the picture into its folder; or stop, saying whether it may be there."""
    progress.writing("uploading the picture", "It may or may not have been uploaded into the folder "
                     "%s, as %r; nothing was shared and the document was not changed."
                     % (found.folder, copy_name))
    try:
        made = session.upload(found.folder, copy_name, found.picture.mime, found.picture.data)
    except google.Unreachable as error:
        raise unanswered(progress, error)
    except google.Answered as error:
        raise Stop(GOOGLE, "Google answered with an error while uploading the picture: %s. "
                   "Nothing was uploaded, shared or changed." % said(error))
    if not made.get("id"):
        raise Stop(GOOGLE, "Google took the uploaded picture but did not say which file it made: look "
                   "for %r in the folder %s; nothing was shared and the document was not changed."
                   % (copy_name, found.folder))
    return Copy(made["id"], made.get("webViewLink") or "the folder %s" % found.folder,
                "%s, in the folder %s" % (copy_name, found.folder))


def _as_its_folder(session, copy):
    """What is to be said of a copy that this run did not share: its folder may have opened it."""
    try:
        ids, wider = _who_can_see(session, copy)
    except (google.Unreachable, google.Answered) as error:
        return ("The copy is kept: %s; whether its folder opens it to others could not be seen (%s). "
                "Look at it: %s" % (copy.kept, error, copy.link))
    if ids:
        return "The uploaded copy %s is open to anyone who has the link, as its folder is: look at it "\
               "(%s). %s" % (copy.kept, copy.link, UNSHARE)
    return wider or "The copy is kept, not shared: %s (%s)." % (copy.kept, copy.link)


def _share(session, copy):
    """Share the copy: (the sharing's id, None), or (None, what went wrong) where it may have been
    shared. Or stop, where Google refused and so it was not."""
    lost = "%s The document was not changed."
    try:
        shared = session.share_with_anyone(copy.id)
    except google.Unreachable as error:
        return None, Stop(GOOGLE, lost % (
            no_answer("sharing the uploaded copy", error)))
    except google.Answered as error:
        raise Stop(GOOGLE, "Google answered with an error while sharing the uploaded copy: %s. "
                   "This run did not share it, and the document was not changed. %s"
                   % (said(error), _as_its_folder(session, copy)))
    except Exception as error:  # noqa: BLE001 (the sharing is taken back before it is told)
        return None, Stop(UNEXPECTED, lost % (
            "Sharing the uploaded copy ended on a fault this command does not expect (%r)." % error))
    if not shared:
        return None, Stop(GOOGLE, lost % "Google shared the uploaded copy but did not say which "
                          "sharing it made.")
    return shared, None


def _change_heeding(stops, change, link):
    """Make the change, ending at once if told to stop. What ended it; None if it was made."""
    begun = False
    try:
        try:
            stops.heed()
            begun = True
            change()
        finally:
            stops.hold()
    except Stop as stop:
        return stop
    except ToldToStop as stop:
        return Stop(stop.exit_code, "This was stopped while the picture was going in, so the picture "
                    "may or may not be in the document: look at it (%s)." % link if begun else
                    "This was stopped before the picture was put in. The document was not changed.")
    except BaseException as error:  # noqa: BLE001 (told once the sharing is taken back)
        return Stop(UNEXPECTED, "Putting the picture in ended on a fault this command does not expect "
                    "(%r), so the picture may or may not be in the document: look at it (%s)."
                    % (error, link))
    return None


def _who_can_see(session, copy):
    """Whom the copy is open to besides people by name: (the ids of its sharings with anyone who has
    the link; what is to be said if a whole organisation can see it, which only its folder can have
    given it, or "")."""
    found = session.sharings(copy.id)
    return [each["id"] for each in found if each.get("type") == "anyone"], (
        "The uploaded copy %s is open to a whole organisation, as its folder is: look at it (%s). %s"
        % (copy.kept, copy.link, UNSHARE) if any(each.get("type") == "domain" for each in found) else "")


def _take_back(session, copy, shared, sleep):
    """Take the sharing back and see that it is gone, trying again for a while, which does no harm.
    Without its id, a sharing with anyone is looked for as long, since Google may still be making
    it. "" once it is seen to be gone; or else what is to be said of the copy."""
    ids, wider, taken, looks, failed = [shared] if shared else [], "", False, 0, None
    for wait in WAITS + (None,):
        try:
            if not ids:
                ids, wider = _who_can_see(session, copy)
            if ids:
                for each in ids:
                    session.unshare(copy.id, each)
                taken = True
                ids, wider = _who_can_see(session, copy)
                if not ids:
                    return wider
                taken, failed = False, "Google still lists it"
            else:
                looks += 1
        except google.Unreachable as error:
            failed = no_answer("taking it back", error)
        except google.Answered as error:
            failed = "Google answered with an error: %s" % said(error)
        except Exception as error:  # noqa: BLE001 (told, as whatever else leaves the copy shared)
            failed = repr(error)
            break
        if wait is not None:
            sleep(wait)
    if taken:
        return ("The sharing of the uploaded copy %s was taken back, but it could not be seen to be "
                "gone (%s). Look at it: %s. %s" % (copy.kept, failed, copy.link, UNSHARE))
    if looks and not ids:
        return ("No sharing of the uploaded copy %s with anyone was found in %d looks over %d "
                "seconds, but Google may still be making it. Look at it once more in a minute: %s. %s"
                % (copy.kept, looks, sum(WAITS), copy.link, UNSHARE + (wider and " " + wider)))
    return ("STILL SHARED: as far as is known, the uploaded copy %s is still shared with anyone who "
            "has the link (%s), because taking the sharing back failed: %s. %s"
            % (copy.kept, copy.link, failed.rstrip("."), UNSHARE))


def put_in(session, found, document, name, link, requests_for, revision, copy_name, sleep,
           progress):
    """Make the one change, with the picture from an address, or from its uploaded copy shared
    only for the change. The line saying what became of the copy ("" for an address); or stop.
    sleep(n) waits n seconds; progress is told what is known at each step."""
    if found.url is not None:
        _change(session, document, name, link, requests_for(found.url), revision, progress)
        return ""
    copy = _upload(session, found, copy_name, progress)
    progress.say("sharing the uploaded copy %s (%s) with anyone who has the link while the picture "
                 "goes in. If this run is killed, take that back by hand: %s."
                 % (copy.kept, copy.link, RESTRICT))
    # From before the sharing is asked for until it is taken back, nothing ends the run but where
    # it is heeded, and there what ended it is kept until the sharing is gone.
    with held(on_stop=lambda: progress.say(
            "told to stop: taking the sharing back first, which can take a minute or two if Google "
            "is slow."), no_halt=True) as stops:
        shared, failed = _share(session, copy)
        if failed is None:
            failed = _change_heeding(stops, lambda: _change(
                session, document, name, link, requests_for(DRIVE_PICTURE % copy.id), revision,
                progress), link)
        left = _take_back(session, copy, shared, sleep)
        if failed is None and stops.unheeded():
            failed = Stop(stops.unheeded(), "The picture is in the document; this was told to stop "
                          "after that.")
    became = failed.message if failed else "The picture is in the document."
    if left:
        raise Stop(GOOGLE, "%s %s" % (left, became))
    if failed is None:
        return "Uploaded copy: %s, kept and no longer shared: %s\n" % (copy.kept, copy.link)
    raise Stop(failed.code, "%s The uploaded copy is kept, not shared: %s (%s)." % (
        became, copy.kept, copy.link))

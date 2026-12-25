"""insert-picture against the stand-in: a picture from a file or an address, every refusal, and
exactly what it writes."""
import json
import os
import signal
import subprocess
import sys

import pytest

from googledocstools import google
from tests.conftest import PICTURE, invented_gif, invented_jpeg, invented_png
from tests.tier2.conftest import DOC_ID, DOC_NAME, PICTURE_URL, PLACE, UPLOADS

UPLOADED = "picture for %s, 2026-11-02 21:50 UTC, a frame grab.png" % DOC_NAME
DRIVE_URI = "https://drive.google.com/uc?id=upload-1"


def _picture(uri=DRIVE_URI, width=220):
    return {"picture": {"uri": uri, "width": width, "unit": "PT", "height": None}}


def _from_file_writes():
    return [("POST", "/upload/drive/v3/files"),
            ("POST", "/drive/v3/files/upload-1/permissions"),
            ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID),
            ("DELETE", "/drive/v3/files/upload-1/permissions/permission-1")]


def _change_requests(fake):
    return [json.loads(c["body"].decode("utf-8"))["requests"] for c in fake.calls
            if c["path"].endswith(":batchUpdate")]


def test_help_names_every_flag_and_contacts_nothing(insert, fake):
    result = insert("--help", defaults=False)
    assert result.code == 0
    for word in ("DOC", "--at", "--image-file", "--image-url", "--caption", "--link", "--width",
                 "--no-centre", "--folder", "UPLOAD_FOLDER_ID", "--settings", "--dry-run",
                 "--timeout", "Restricted"):
        assert word in result.out
    assert fake.calls == []


# --- from a file -----------------------------------------------------------------------------

def test_a_picture_from_a_file_is_uploaded_shared_for_the_change_alone_and_unshared(insert, fake):
    result = insert()
    assert (result.code, result.err) == (0, "")
    assert fake.writes() == _from_file_writes()
    assert fake.paragraphs(DOC_ID) == [
        [("Words before.", {})], [(PICTURE, _picture())], [("Words after.", {})]]
    copy = fake.files["upload-1"]
    assert (copy["name"], copy["parents"], copy["mimeType"], copy["data"], copy["permissions"]) == (
        UPLOADED, [UPLOADS], "image/png", insert.file.read_bytes(), [])
    assert fake.alignments(DOC_ID) == [None, "CENTER", None]
    assert result.out == (
        "Document: %s\nLink: %s\nIn place of: %s\nPicture: %s (PNG, 16 x 12 pixels)\n"
        "Uploaded copy: %s, in the folder %s, kept and no longer shared: %s\n"
        "Width: 220 pt\nCentred: yes\nCaption paragraphs: 0\n"
        % (DOC_NAME, fake.link(DOC_ID), PLACE, insert.file, UPLOADED, UPLOADS,
           fake.link("upload-1")))


@pytest.mark.parametrize("data,mime", [
    (invented_png(), "image/png"), (invented_jpeg(), "image/jpeg"), (invented_gif(), "image/gif")])
def test_a_png_a_jpeg_and_a_gif_each_go_up_as_what_they_are(insert, fake, data, mime):
    insert.file.write_bytes(data)
    assert insert().code == 0
    assert fake.files["upload-1"]["mimeType"] == mime


def test_a_file_name_with_spaces_quotes_and_non_ascii_is_data(insert, fake, tmp_path):
    named = tmp_path / "it's a \"frame\" $HOME café 🐿️.png"
    named.write_bytes(invented_png())
    result = insert(DOC_ID, "--at", PLACE, "--image-file", str(named), defaults=False)
    assert result.code == 0
    assert fake.files["upload-1"]["name"] == (
        "picture for %s, 2026-11-02 21:50 UTC, %s" % (DOC_NAME, named.name))


@pytest.mark.parametrize("data,told", [
    (b"Just words.\n", "not a PNG, JPEG or GIF"), (b"", "is empty")])
def test_a_file_that_is_not_a_picture_is_refused_before_google_is_asked(insert, fake, data, told):
    insert.file.write_bytes(data)
    result = insert()
    assert result.code == 2 and told in result.err and str(insert.file) in result.err
    assert fake.calls == []


def test_an_over_large_file_is_refused_before_google_is_asked(insert, fake):
    from googledocstools.picture_file import LARGEST

    with open(str(insert.file), "wb") as handle:
        handle.truncate(LARGEST + 1)
    result = insert()
    assert result.code == 2 and "50 MB" in result.err and fake.calls == []


def test_no_upload_folder_is_refused_before_google_is_asked(insert, fake):
    insert.settings.write_text("", encoding="utf-8")
    result = insert()
    assert result.code == 2 and "UPLOAD_FOLDER_ID" in result.err and "--folder" in result.err
    assert fake.calls == []


def test_the_folder_flag_wins_over_the_setting(insert, fake):
    from tests.conftest import FOLDER

    fake.add("other-folder", "Other", FOLDER)
    assert insert("--folder", "other-folder").code == 0
    assert fake.files["upload-1"]["parents"] == ["other-folder"]


@pytest.mark.parametrize("change", ["missing", "trashed", "not a folder"])
def test_a_folder_that_is_not_one_this_account_can_use_is_exit_5_and_nothing_is_uploaded(
        insert, fake, change):
    if change == "missing":
        del fake.files[UPLOADS]
    elif change == "trashed":
        fake.files[UPLOADS]["trashed"] = True
    else:
        fake.files[UPLOADS]["mimeType"] = "image/png"
    result = insert()
    assert result.code == 5 and UPLOADS in result.err and fake.writes() == []


# --- from an address -------------------------------------------------------------------------

def test_a_picture_from_an_address_is_fetched_by_google_with_nothing_uploaded_or_shared(
        insert, fake):
    insert.settings.write_text("", encoding="utf-8")
    result = insert(DOC_ID, "--at", PLACE, "--image-url", PICTURE_URL, defaults=False)
    assert result.code == 0
    assert fake.writes() == [("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)]
    assert fake.paragraphs(DOC_ID)[1] == [(PICTURE, _picture(PICTURE_URL))]
    assert "Picture: %s\n" % PICTURE_URL in result.out and "Uploaded copy" not in result.out


@pytest.mark.parametrize("address", [
    "http://example.org/a.png", "example.org/a.png", "", "https://", "https://a b.png",
    "https://example.org/a.png\n", "file:///etc/passwd", "https://example.org/" + "a" * 2000])
def test_an_address_that_is_not_a_plain_https_one_is_refused(insert, fake, address):
    result = insert(DOC_ID, "--at", PLACE, "--image-url", address, defaults=False)
    assert result.code == 2 and "--image-url" in result.err and fake.calls == []


def test_google_refusing_to_fetch_an_address_is_exit_4_with_its_words(insert, fake):
    fake.unfetchable.add(PICTURE_URL)
    result = insert(DOC_ID, "--at", PLACE, "--image-url", PICTURE_URL, defaults=False)
    assert result.code == 4 and "problem retrieving the image" in result.err
    assert "Nothing was written" in result.err and fake.paragraphs(DOC_ID)[1] == [(PLACE, {})]


@pytest.mark.parametrize("argv", [
    (DOC_ID, "--at", PLACE), (DOC_ID, "--at", PLACE, "--image-url", PICTURE_URL,
                              "--image-file", "x.png")])
def test_one_source_and_not_both_must_be_given(insert, fake, argv):
    result = insert(*argv, defaults=False)
    assert result.code == 2 and "--image-file" in result.err and "--image-url" in result.err
    assert fake.calls == []


# --- the caption, the link, the width, the centring ------------------------------------------

def test_a_caption_follows_the_picture_in_its_markup_a_point_smaller(insert, fake):
    assert insert("--caption", "A **frame** grab.\n\nSecond line.").code == 0
    small = {"fontSize": {"magnitude": 10, "unit": "PT"}}
    assert fake.paragraphs(DOC_ID) == [
        [("Words before.", {})], [(PICTURE, _picture())],
        [("A ", small), ("frame", dict(small, bold=True)), (" grab.", small)],
        [("Second line.", small)], [("Words after.", {})]]
    assert fake.alignments(DOC_ID) == [None, "CENTER", "CENTER", "CENTER", None]


def test_a_caption_whose_markup_is_wrong_is_refused(insert, fake):
    result = insert("--caption", "An **open mark")
    assert result.code == 2 and "--caption" in result.err and fake.calls == []


def test_a_link_goes_on_the_picture_itself(insert, fake):
    assert insert("--link", "https://v.example/watch?v=1&t=2").code == 0
    assert fake.paragraphs(DOC_ID)[1] == [
        (PICTURE, dict(_picture(), link={"url": "https://v.example/watch?v=1&t=2"}))]


@pytest.mark.parametrize("link", ["ftp://x.example/a", "https://a b", "x" * 10, ""])
def test_a_link_that_is_not_a_web_address_is_refused(insert, fake, link):
    result = insert("--link", link)
    assert result.code == 2 and "--link" in result.err and fake.calls == []


def test_width_and_no_centre(insert, fake):
    assert insert("--width", "180", "--no-centre").code == 0
    assert fake.paragraphs(DOC_ID)[1] == [(PICTURE, _picture(width=180))]
    assert fake.alignments(DOC_ID) == [None, None, None]


@pytest.mark.parametrize("width", ["0", "-10", "wide", "inf", "nan"])
def test_a_width_that_is_not_a_number_above_0_is_refused(insert, fake, width):
    result = insert("--width", width)
    assert result.code == 2 and "--width" in result.err and fake.calls == []


# --- where it goes ---------------------------------------------------------------------------

def test_words_not_there_or_there_twice_are_exit_5_and_nothing_is_uploaded(insert, fake):
    result = insert(DOC_ID, "--at", "no such words", "--image-file", str(insert.file),
                    defaults=False)
    assert result.code == 5 and "no such words" in result.err and fake.writes() == []
    insert.document([PLACE, "Words.", PLACE])
    result = insert()
    assert result.code == 5 and "2 times" in result.err and fake.writes() == []


def test_words_not_alone_in_their_paragraph_are_exit_5(insert, fake):
    insert.document(["See it here: " + PLACE])
    result = insert()
    assert result.code == 5 and "alone in its paragraph" in result.err and fake.writes() == []
    assert "other words shares it" in result.err


# --- --dry-run -------------------------------------------------------------------------------

def test_dry_run_reads_and_says_what_it_would_do_and_writes_nothing(insert, fake):
    result = insert("--dry-run", "--caption", "A caption.", "--link", "https://v.example/x")
    assert result.code == 0 and fake.writes() == []
    assert result.out == (
        "Dry run: nothing was uploaded, shared or changed.\n"
        "Document: %s\nLink: %s\nIn place of: %s\nPicture: %s (PNG, 16 x 12 pixels)\n"
        "Would upload: %s, into the folder %s, shared only while it goes in\n"
        "Width: 220 pt\nCentred: yes\nCaption paragraphs: 1\nCaption size: 10 pt\n"
        "Picture link: https://v.example/x\n"
        % (DOC_NAME, fake.link(DOC_ID), PLACE, insert.file, UPLOADED, UPLOADS))


# --- when Google fails -----------------------------------------------------------------------

def test_a_document_changed_meanwhile_is_exit_4_and_the_copy_is_still_unshared(insert, fake):
    fake.edited_after_reading = True
    result = insert()
    assert result.code == 4 and "changed by someone" in result.err
    assert fake.writes() == _from_file_writes()
    assert fake.files["upload-1"]["permissions"] == []
    assert "kept, not shared" in result.err and UPLOADED in result.err


def test_sharing_that_cannot_be_taken_back_fails_the_run_loudly(insert, fake):
    fake.unshare_refused = True
    result = insert()
    assert result.code == 4
    assert "STILL SHARED" in result.err and fake.link("upload-1") in result.err
    assert "Restricted" in result.err and "The picture is in the document" in result.err
    assert fake.files["upload-1"]["permissions"] != []
    assert fake.paragraphs(DOC_ID)[1] == [(PICTURE, _picture())]


def test_sharing_that_cannot_be_taken_back_after_a_failed_change_says_both(insert, fake):
    fake.unshare_refused = True
    fake.edited_after_reading = True
    result = insert()
    assert result.code == 4 and "STILL SHARED" in result.err and "changed by someone" in result.err


@pytest.mark.parametrize("path,told", [
    ("/upload/drive/v3/files", "uploading the picture"),
    ("/drive/v3/files/upload-1/permissions", "sharing the uploaded copy")])
def test_an_error_from_google_on_the_upload_or_the_share_is_exit_4_and_the_document_untouched(
        insert, fake, path, told):
    fake.answers[("POST", path)] = (500, {"error": {"code": 500, "message": "Backend Error"}})
    result = insert()
    assert result.code == 4 and told in result.err and "Backend Error" in result.err
    assert fake.paragraphs(DOC_ID)[1] == [(PLACE, {})]
    assert not [c for c in fake.calls if c["path"].endswith(":batchUpdate")]


@pytest.mark.parametrize("after,told", [
    (0, "signing in"), (1, "looking up the document"), (2, "looking up the folder")])
def test_google_out_of_reach_at_each_early_step_is_exit_4_naming_the_step(
        insert, fake, after, told):
    fake.unreachable_after = after
    result = insert()
    assert result.code == 4 and told in result.err and "Nothing was changed" in result.err


@pytest.mark.parametrize("after,told", [
    (3, "looking up the folder"), (4, "reading the document"),
    (5, "may or may not have been uploaded"),
    (7, "may or may not be in the document")])
def test_google_out_of_reach_at_each_later_step_is_exit_4_saying_what_may_have_happened(
        insert, fake, after, told):
    fake.unreachable_after = after
    result = insert()
    assert result.code == 4 and told in result.err and result.out == ""


def test_google_out_of_reach_while_unsharing_is_loud(insert, fake):
    fake.unreachable_after = 8
    result = insert()
    assert result.code == 4 and "STILL SHARED" in result.err


def test_a_missing_secret_is_exit_3_and_nothing_is_contacted(insert, fake, env):
    environment = dict(env)
    del environment["GOOGLE_OAUTH_CLIENT_SECRET"]
    result = insert(environment=environment)
    assert result.code == 3 and fake.calls == []


def test_no_such_document_is_exit_5(insert, fake):
    result = insert("no-such-document-at-all", "--at", PLACE, "--image-file", str(insert.file),
                    defaults=False)
    assert result.code == 5 and fake.writes() == []


def test_the_timeout_goes_with_every_call(insert, fake):
    assert insert("--timeout", "9").code == 0
    assert {call["timeout"] for call in fake.calls} == {9.0}


def test_the_command_runs_from_any_folder(tmp_path):
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    done = subprocess.run(
        [sys.executable, os.path.join(here, "insert-picture"), "--help"], cwd=str(tmp_path),
        capture_output=True, text=True, env={"PATH": os.environ["PATH"]}, check=False)
    assert done.returncode == 0 and "--image-file" in done.stdout and done.stderr == ""


def test_an_error_from_google_while_reading_is_exit_4_with_its_words(insert, fake):
    fake.answers[("GET", "/v1/documents/%s" % DOC_ID)] = (
        500, {"error": {"code": 500, "message": "Backend Error"}})
    result = insert()
    assert result.code == 4 and "Backend Error" in result.err and fake.writes() == []


def test_the_settings_file_in_the_home_folder_is_read(insert, fake, env, tmp_path, monkeypatch,
                                                      capsys):
    from googledocstools import insert_picture

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    code = insert_picture.main([DOC_ID, "--at", PLACE, "--image-file", str(insert.file)],
                               env=env, send=fake)
    capsys.readouterr()
    assert code == 0 and fake.files["upload-1"]["parents"] == [UPLOADS]

# --- however the run ends, the sharing is taken back -------------------------------------------

CHANGE = ("POST", "/v1/documents/%s:batchUpdate" % DOC_ID)
UPLOAD = ("POST", "/upload/drive/v3/files")
SHARE = ("POST", "/drive/v3/files/upload-1/permissions")
LIST = ("GET", "/drive/v3/files/upload-1/permissions")
UNSHARE = ("DELETE", "/drive/v3/files/upload-1/permissions/permission-1")
ENDINGS = [(signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129), (signal.SIGQUIT, 131)]
WAITED = [1, 2, 5, 10, 20]  # seconds between the tries, when all are needed
FAULT = RuntimeError("an invented fault")


def _raises(error):
    def instead(call):
        raise error
    return instead


def _done_then(fake, outcome):
    """Google does what it is asked, and its answer is lost: an error raised, or another answer."""
    def instead(call):
        fake._answer(call)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    return instead


def _last(fake):
    return fake.calls[-1]["method"], fake.calls[-1]["path"]


def test_a_change_that_breaks_is_unshared_and_told_in_plain_words(insert, fake):
    fake.instead[CHANGE] = _raises(FAULT)
    result = insert()
    assert result.code == 5 and result.out == ""
    assert fake.writes() == _from_file_writes()
    assert fake.files["upload-1"]["permissions"] == []
    assert "a fault this command does not expect (RuntimeError('an invented fault'))" in result.err
    assert "may or may not be in the document" in result.err and "kept, not shared" in result.err


@pytest.mark.parametrize("number,code", ENDINGS)
def test_a_run_stopped_during_the_change_takes_the_sharing_back_at_once(
        insert, fake, outside, number, code):
    fake.instead[CHANGE] = outside(number)
    result = insert()
    assert result.code == code and result.out == ""
    assert fake.writes() == _from_file_writes() and _last(fake) == LIST
    assert fake.files["upload-1"]["permissions"] == []
    assert "stopped while the picture was going in" in result.err
    assert "may or may not be in the document: look at it (%s)" % fake.link(DOC_ID) in result.err
    assert "kept, not shared: %s" % UPLOADED in result.err


@pytest.mark.parametrize("number,code", ENDINGS)
def test_a_run_stopped_while_the_sharing_is_asked_for_waits_for_its_id_and_takes_it_back(
        insert, fake, outside, number, code):
    fake.instead[SHARE] = outside(number, then=fake)
    result = insert()
    assert result.code == code and result.out == ""
    assert fake.writes() == [UPLOAD, SHARE, UNSHARE] and _last(fake) == LIST
    assert fake.files["upload-1"]["permissions"] == []
    assert "stopped before the picture was put in" in result.err
    assert "The document was not changed" in result.err
    assert "kept, not shared: %s" % UPLOADED in result.err


@pytest.mark.parametrize("number,code", ENDINGS)
def test_a_run_stopped_while_the_sharing_is_taken_back_takes_it_back_and_then_stops(
        insert, fake, outside, number, code):
    fake.instead[UNSHARE] = outside(number, then=fake)
    result = insert()
    assert result.code == code and result.out == ""
    assert "The picture is in the document" in result.err
    assert "kept, not shared: %s" % UPLOADED in result.err
    assert fake.files["upload-1"]["permissions"] == [] and _last(fake) == LIST


def test_stopped_twice_as_a_closed_window_does_it_still_takes_the_sharing_back(
        insert, fake, outside):
    fake.instead[CHANGE] = outside(signal.SIGHUP)
    fake.instead[UNSHARE] = outside(signal.SIGHUP, then=fake)
    result = insert()
    assert result.code == 129
    assert fake.files["upload-1"]["permissions"] == []


def test_a_run_told_to_outlive_its_window_goes_on_when_the_window_closes(insert, fake, outside):
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # as nohup does; the fixture puts it back
    fake.instead[CHANGE] = outside(signal.SIGHUP, then=fake)
    result = insert()
    assert (result.code, result.err) == (0, "")
    assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN


def test_what_the_signals_did_before_is_put_back_after_a_run(insert, outside):
    before = [signal.getsignal(number) for number, _ in ENDINGS]
    assert insert().code == 0
    assert [signal.getsignal(number) for number, _ in ENDINGS] == before


LOST = [(google.Unreachable("timed out"), "could not be reached"),
        ((200, b"not JSON"), "did not say whether"), ((200, b"{}"), "did not say which"),
        ((503, b'{"error": {"message": "Try later"}}'), "Try later"),
        ((408, b'{"error": {"message": "Too slow"}}'), "Too slow")]


@pytest.mark.parametrize("outcome,told", LOST)
def test_a_sharing_whose_answer_is_lost_is_looked_for_and_taken_back(
        insert, fake, outcome, told):
    fake.instead[SHARE] = _done_then(fake, outcome)
    result = insert()
    assert result.code == 4 and result.out == ""
    assert fake.files["upload-1"]["permissions"] == []
    assert fake.writes() == [UPLOAD, SHARE, UNSHARE] and _last(fake) == LIST
    assert told in result.err and "The document was not changed" in result.err
    assert "kept, not shared: %s" % UPLOADED in result.err


def test_a_sharing_whose_answer_is_lost_and_that_is_not_seen_is_never_said_not_to_be_there(
        insert, fake):
    fake.answers[SHARE] = (503, {"error": {"code": 503, "message": "Try later"}})
    result = insert()
    assert result.code == 4 and "not shared" not in result.err
    assert "found in 6 looks over 38 seconds" in result.err
    assert "Look at it once more in a minute: %s" % fake.link("upload-1") in result.err
    assert "The document was not changed" in result.err and "Restricted" in result.err
    assert fake.writes() == [UPLOAD, SHARE] and _last(fake) == LIST and insert.slept == WAITED


@pytest.mark.parametrize("looks", [1, 2, 5])
def test_a_sharing_google_makes_after_the_first_look_is_seen_and_taken_back(insert, fake, looks):
    asked = []

    def answer_lost(call):
        asked.append(call)
        return 504, b""

    def seen_late(call):
        if len(insert.slept) == looks and not fake.files["upload-1"]["permissions"]:
            fake._answer(asked[0])
        status, answer = fake._answer(call)
        return status, json.dumps(answer).encode()

    fake.instead[SHARE], fake.instead[LIST] = answer_lost, seen_late
    fake.instead[UNSHARE] = lambda call: (fake.instead.pop(LIST), fake._answer(call))[1]
    result = insert()
    assert result.code == 4 and "kept, not shared" in result.err
    assert insert.slept == WAITED[:looks] and fake.files["upload-1"]["permissions"] == []


def test_a_sharing_still_listed_after_it_was_taken_back_is_taken_back_again(insert, fake):
    looks = []

    def still_there(call):
        looks.append(call)
        listed = [{"id": "permission-1", "type": "anyone"}] if len(looks) == 1 else []
        return 200, json.dumps({"permissions": listed}).encode()

    fake.instead[LIST] = still_there
    result = insert()
    assert (result.code, result.err) == (0, "") and insert.slept == WAITED[:1]
    assert fake.writes().count(UNSHARE) == 2


def test_a_sharing_taken_back_that_cannot_be_seen_to_be_gone_is_told_as_that(insert, fake):
    fake.answers[LIST] = (503, {"error": {"code": 503, "message": "Try later"}})
    result = insert()
    assert result.code == 4 and "STILL SHARED" not in result.err
    assert "was taken back, but it could not be seen to be gone" in result.err
    assert "Try later" in result.err and fake.link("upload-1") in result.err
    assert "The picture is in the document" in result.err


@pytest.mark.parametrize("moment", [SHARE, CHANGE, UNSHARE])
def test_ctrl_z_does_not_halt_a_run_while_the_copy_is_shared(insert, fake, outside, moment):
    fake.instead[moment] = outside(signal.SIGTSTP, then=fake)
    result = insert()
    assert (result.code, result.err) == (0, "")
    assert fake.files["upload-1"]["permissions"] == []


def test_the_copy_is_named_before_it_is_shared(insert, fake):
    said = []
    fake.instead[SHARE] = lambda call: (said.append(sys.stderr.getvalue()), fake.instead.pop(SHARE),
                                        fake(call["method"], call["url"], call["headers"],
                                             call["body"], 5))[2]
    result = insert()
    assert result.sharing == (
        "insert-picture: sharing the uploaded copy %s, in the folder %s (%s) with anyone who has the "
        "link while the picture goes in. If this run is killed, take that back by hand: open it in "
        "Drive, choose Share, and set General access to Restricted.\n"
        % (UPLOADED, UPLOADS, fake.link("upload-1")))
    assert said == [result.sharing]


@pytest.mark.parametrize("moment", [SHARE, CHANGE, UNSHARE])
def test_a_stop_is_answered_at_once_with_what_is_done_first(insert, fake, outside, moment):
    fake.instead[moment] = outside(signal.SIGINT, then=None if moment is CHANGE else fake)
    result = insert()
    assert result.told == ("insert-picture: told to stop: taking the sharing back first, which can "
                           "take a minute or two if Google is slow.\n")


@pytest.mark.parametrize("moment", [SHARE, CHANGE])
def test_a_window_that_is_gone_does_not_keep_the_sharing_from_being_taken_back(
        insert, fake, outside, monkeypatch, moment):
    class Gone:
        def write(self, text):
            raise OSError(5, "Input/output error")

        flush = write

    fake.instead[moment] = outside(signal.SIGHUP, then=None if moment is CHANGE else fake)
    monkeypatch.setattr(sys, "stderr", Gone())
    assert insert().code == 129
    assert fake.files["upload-1"]["permissions"] == [] and _last(fake) == LIST


@pytest.mark.parametrize("kind", ["anyone", "domain"])
def test_a_folder_that_is_itself_open_is_refused_before_anything_is_uploaded(insert, fake, kind):
    fake.files[UPLOADS]["permissions"].append({"id": "open", "type": kind, "role": "reader"})
    result = insert()
    assert result.code == 5 and fake.writes() == []
    assert "is itself open to" in result.err and "every copy in it" in result.err
    assert "Nothing was changed" in result.err


def test_a_folder_shared_with_people_by_name_is_used_and_said(insert, fake):
    fake.files[UPLOADS]["permissions"].append({"id": "person", "type": "user", "role": "writer"})
    result = insert()
    assert (result.code, result.err) == (0, "") and "kept and no longer shared" in result.out


FOLDER_SHARING = ("GET", "/drive/v3/files/%s/permissions" % UPLOADS)


@pytest.mark.parametrize("status", [403, 404])
def test_a_folder_whose_sharing_this_account_may_not_see_is_used_and_said(insert, fake, status):
    fake.answers[FOLDER_SHARING] = (status, {"error": {"code": status, "message": "Not for you"}})
    result = insert()
    assert result.code == 0
    assert "how the upload folder is shared could not be seen" in result.err
    assert "look at it once" in result.err and fake.link(UPLOADS) in result.err


@pytest.mark.parametrize("answer", [
    (503, {"error": {"code": 503, "message": "Try later"}}),
    (429, {"error": {"code": 429, "message": "Too often"}}), (200, {"no": "list"})])
def test_a_look_at_the_folders_sharing_that_fails_stops_before_the_upload(insert, fake, answer):
    fake.answers[FOLDER_SHARING] = answer
    result = insert()
    assert result.code == 4 and fake.writes() == [] and result.out == ""
    assert "looking up the folder" in result.err and "Nothing was changed" in result.err


@pytest.mark.parametrize("answer_lost", [False, True])
def test_a_copy_open_to_an_organisation_through_its_folder_is_never_said_not_to_be_shared(
        insert, fake, answer_lost):
    fake.answers[FOLDER_SHARING] = (403, {"error": {"code": 403, "message": "Not for you"}})

    def shared(call):
        fake.files["upload-1"]["permissions"].append({"id": "from-the-folder", "type": "domain"})
        status, answer = fake._answer(call)
        return (504, b"") if answer_lost else (status, json.dumps(answer).encode())

    fake.instead[SHARE] = shared
    result = insert()
    assert result.code == 4 and "not shared" not in result.err
    assert "open to a whole organisation" in result.err and fake.link("upload-1") in result.err
    assert [each["type"] for each in fake.files["upload-1"]["permissions"]] == ["domain"]
    assert insert.slept == []


def test_only_the_sharing_with_anyone_is_taken_back_when_its_id_is_not_known(insert, fake):
    def with_a_person(call):
        fake.files["upload-1"]["permissions"].append({"id": "person-1", "type": "user"})
        fake._answer(call)
        return 200, b"not JSON"

    fake.instead[SHARE] = with_a_person
    assert insert().code == 4
    assert [each["id"] for each in fake.files["upload-1"]["permissions"]] == ["person-1"]


def test_an_unforeseen_fault_while_sharing_still_ends_with_the_sharing_taken_back(insert, fake):
    fake.instead[SHARE] = _done_then(fake, FAULT)
    result = insert()
    assert result.code == 5 and "RuntimeError('an invented fault')" in result.err
    assert "The document was not changed" in result.err and "kept, not shared" in result.err
    assert fake.files["upload-1"]["permissions"] == []


def test_a_sharing_google_refuses_is_said_not_to_have_been_made(insert, fake):
    fake.answers[SHARE] = (403, {"error": {"code": 403, "message": "Sharing is off here"}})
    result = insert()
    assert result.code == 4 and "Sharing is off here" in result.err
    assert "This run did not share it, and the document was not changed" in result.err
    assert "The copy is kept, not shared: %s" % UPLOADED in result.err
    assert fake.writes() == [UPLOAD, SHARE] and _last(fake) == LIST


@pytest.mark.parametrize("outcome", [google.Unreachable("timed out"),
                                     (503, b'{"error": {"message": "Try later"}}')])
def test_taking_the_sharing_back_is_tried_three_times(insert, fake, outcome):
    tries = []

    def twice_lost(call):
        tries.append(call)
        if len(tries) < 3:
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return fake._answer(call)

    fake.instead[UNSHARE] = twice_lost
    result = insert()
    assert (result.code, result.err) == (0, "")
    assert len(tries) == 3 and insert.slept == WAITED[:2]
    assert fake.files["upload-1"]["permissions"] == []


def test_a_sharing_taken_back_whose_answer_is_lost_is_found_gone_at_the_next_try(insert, fake):
    fake.instead[UNSHARE] = lambda call: (
        (fake._answer(call)[0], b"") if insert.slept else _done_then(fake, (502, b""))(call))
    result = insert()
    assert (result.code, result.err) == (0, "")
    assert fake.files["upload-1"]["permissions"] == []


def test_a_sharing_that_cannot_be_taken_back_is_loud_after_six_tries(insert, fake):
    fake.unshare_refused = True
    result = insert()
    assert result.code == 4 and result.out == ""
    assert fake.writes().count(UNSHARE) == 6 and insert.slept == WAITED
    assert "STILL SHARED" in result.err and fake.link("upload-1") in result.err
    assert "Restricted" in result.err and "Internal Error" in result.err
    assert "The picture is in the document" in result.err


@pytest.mark.parametrize("answer", [(503, {"error": {"code": 503, "message": "Try later"}}),
                                    (200, {"no": "list"})])
def test_a_sharing_that_cannot_even_be_looked_for_is_loud(insert, fake, answer):
    fake.instead[SHARE] = _done_then(fake, (200, b"not JSON"))
    fake.answers[LIST] = answer
    result = insert()
    assert result.code == 4 and "STILL SHARED" in result.err
    assert "The document was not changed" in result.err


def test_a_stopped_change_whose_sharing_cannot_be_taken_back_is_loud(insert, fake, outside):
    fake.instead[CHANGE] = outside(signal.SIGINT)
    fake.unshare_refused = True
    result = insert()
    assert result.code == 4 and result.out == ""
    assert "STILL SHARED" in result.err and fake.link("upload-1") in result.err
    assert "stopped while the picture was going in" in result.err
    assert "may or may not be in the document: look at it (%s)" % fake.link(DOC_ID) in result.err


def test_an_unforeseen_fault_whose_sharing_cannot_be_taken_back_is_loud(insert, fake):
    fake.instead[CHANGE] = _raises(FAULT)
    fake.unshare_refused = True
    result = insert()
    assert result.code == 4 and "STILL SHARED" in result.err
    assert "a fault this command does not expect (RuntimeError('an invented fault'))" in result.err
    assert "may or may not be in the document" in result.err


def test_an_unforeseen_fault_while_taking_the_sharing_back_is_loud(insert, fake):
    fake.instead[UNSHARE] = _raises(FAULT)
    result = insert()
    assert result.code == 4 and result.out == ""
    assert "STILL SHARED" in result.err and "RuntimeError('an invented fault')" in result.err
    assert "The picture is in the document" in result.err


def test_an_answer_to_the_change_cut_short_is_exit_4_and_the_copy_unshared(
        insert, fake, cut_short):
    fake.instead[CHANGE] = lambda call: google.https_send(
        call["method"], cut_short(), call["headers"], call["body"], 5)
    result = insert()
    assert result.code == 4 and result.out == ""
    assert "could not be reached while putting the picture in: its answer was cut short" in (
        result.err)
    assert "may or may not be in the document" in result.err
    assert "kept, not shared" in result.err
    assert fake.files["upload-1"]["permissions"] == []


def test_google_out_of_reach_from_the_sharing_on_is_loud(insert, fake):
    fake.unreachable_after = 6
    result = insert()
    assert result.code == 4 and "STILL SHARED" in result.err and result.out == ""
    assert "The document was not changed" in result.err and insert.slept == WAITED


def test_an_upload_google_gives_no_id_for_is_not_shared_and_the_run_says_so(insert, fake):
    fake.instead[UPLOAD] = _done_then(fake, (200, b"{}"))
    result = insert()
    assert result.code == 4 and fake.writes() == [UPLOAD]
    assert "did not say which file it made" in result.err and UPLOADED in result.err
    assert "nothing was shared and the document was not changed" in result.err


@pytest.mark.parametrize("character,said", [("\uf8ff", "U+F8FF"), ("\x07", "U+0007"), ("a\rb", "U+000D")])
def test_a_caption_with_a_character_google_would_drop_is_refused_before_google_is_asked(
        insert, fake, character, said):
    result = insert("--caption", "Made on a Mac %s, *for a check*" % character)
    assert result.code == 2 and fake.calls == [] and result.out == ""
    assert "--caption: it holds a character Google would drop (%s). Nothing was changed" % said in (
        result.err)


REFUSED = (403, {"error": {"code": 403, "message": "Sharing is off here"}})


@pytest.mark.parametrize("kind,told", [
    ("anyone", "open to anyone who has the link"), ("domain", "open to a whole organisation")])
def test_a_sharing_refused_of_a_copy_open_through_its_folder_is_not_said_to_be_unshared(
        insert, fake, kind, told):
    fake.answers[FOLDER_SHARING] = (403, {"error": {"code": 403, "message": "Not for you"}})

    def refused(call):
        fake.files["upload-1"]["permissions"].append({"id": "from-the-folder", "type": kind})
        return REFUSED[0], json.dumps(REFUSED[1]).encode()

    fake.instead[SHARE] = refused
    result = insert()
    assert result.code == 4 and "not shared" not in result.err
    assert told in result.err and fake.link("upload-1") in result.err


def test_a_sharing_refused_whose_copy_cannot_be_looked_at_says_so(insert, fake):
    fake.answers[SHARE] = REFUSED
    fake.answers[LIST] = (503, {"error": {"code": 503, "message": "Try later"}})
    result = insert()
    assert result.code == 4 and "not shared" not in result.err
    assert "whether its folder opens it to others could not be seen" in result.err
    assert "Sharing is off here" in result.err and fake.link("upload-1") in result.err


@pytest.mark.parametrize("reason", ["userRateLimitExceeded", "rateLimitExceeded", "dailyLimitExceeded"])
def test_too_many_requests_is_not_taken_for_a_folder_this_account_may_not_see(insert, fake, reason):
    # Google answers these with 403 too (its page on Drive's errors, read 25 December 2026).
    fake.answers[FOLDER_SHARING] = (403, {"error": {
        "errors": [{"domain": "usageLimits", "reason": reason, "message": "Slow down"}],
        "code": 403, "message": "Slow down"}})
    result = insert()
    assert result.code == 4 and fake.writes() == []
    assert "looking up the folder" in result.err and "Slow down" in result.err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_caption_with_windows_line_ends_is_two_paragraphs(insert, fake):
    assert insert("--caption", "Made up.\r\n\r\nFor a check.").code == 0
    assert [runs[0][0] for runs in fake.paragraphs(DOC_ID)[2:4]] == ["Made up.", "For a check."]

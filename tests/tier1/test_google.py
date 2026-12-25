"""Each call to Google: what is sent, and what is made of the answer."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from googledocstools import google
from tests.conftest import (
    ACCESS_TOKEN,
    CLIENT_ID,
    CLIENT_SECRET,
    DOC,
    FOLDER,
    REFRESH_TOKEN,
)

HOSTILE = "it's a \\ \"test\"\n$HOME </script> é 🐿️ ' or name != '"


def signed_in(fake):
    session = google.Google(fake, 30)
    session.refresh(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN)
    return session


def test_refresh_posts_the_form_to_the_token_address_and_keeps_the_access_token(fake):
    session = google.Google(fake, 12)
    session.refresh(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN)
    call = fake.calls[0]
    assert (call["method"], call["url"]) == ("POST", "https://oauth2.googleapis.com/token")
    assert call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    assert call["timeout"] == 12
    assert session.token == ACCESS_TOKEN


def test_a_refused_refresh_token_is_a_refused_sign_in_with_googles_reason(fake):
    session = google.Google(fake, 30)
    with pytest.raises(google.SignInRefused) as error:
        session.refresh(CLIENT_ID, CLIENT_SECRET, "stale")
    assert "invalid_grant" in str(error.value)
    assert "expired or revoked" in str(error.value)


def test_a_refused_client_is_a_refused_sign_in(fake):
    session = google.Google(fake, 30)
    with pytest.raises(google.SignInRefused) as error:
        session.refresh(CLIENT_ID, "wrong", REFRESH_TOKEN)
    assert "invalid_client" in str(error.value)


def test_a_refusal_never_repeats_the_secrets_it_was_given(fake):
    session = google.Google(fake, 30)
    with pytest.raises(google.SignInRefused) as error:
        session.refresh(CLIENT_ID, "wrong-secret-value", "stale-token-value")
    assert "wrong-secret-value" not in str(error.value)
    assert "stale-token-value" not in str(error.value)


def test_a_token_reply_without_an_access_token_is_an_error_from_google(fake):
    fake.answers[("POST", "/token")] = (200, {"token_type": "Bearer"})
    with pytest.raises(google.Answered):
        google.Google(fake, 30).refresh(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN)


def test_a_server_error_from_the_token_address_is_not_called_a_refusal(fake):
    fake.answers[("POST", "/token")] = (503, {"error": "backend_error"})
    with pytest.raises(google.Answered) as error:
        google.Google(fake, 30).refresh(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN)
    assert error.value.status == 503


def test_describe_asks_for_the_five_facts_with_the_access_token(fake):
    fake.add("doc-1", "Template", DOC)
    session = signed_in(fake)
    assert session.describe("doc-1") == {
        "id": "doc-1", "name": "Template", "mimeType": DOC, "trashed": False,
        "webViewLink": fake.link("doc-1"),
    }
    call = fake.calls[-1]
    assert (call["method"], call["host"], call["path"]) == (
        "GET", "www.googleapis.com", "/drive/v3/files/doc-1")
    assert call["query"] == {"fields": ["id,name,mimeType,trashed,webViewLink"]}
    assert call["headers"]["Authorization"] == "Bearer " + ACCESS_TOKEN


def test_describe_gives_nothing_for_a_file_google_does_not_know(fake):
    assert signed_in(fake).describe("nowhere") is None


def test_an_id_with_hostile_characters_stays_one_piece_of_the_address(fake):
    fake.add("a/b?c#d e", "Odd", DOC)
    session = signed_in(fake)
    assert session.describe("a/b?c#d e")["name"] == "Odd"
    assert fake.calls[-1]["raw_path"] == "/drive/v3/files/a%2Fb%3Fc%23d%20e"


def test_account_is_the_address_google_gives_for_the_token(fake):
    fake.account = "someone@example.org"
    assert signed_in(fake).account() == "someone@example.org"
    call = fake.calls[-1]
    assert (call["method"], call["path"]) == ("GET", "/drive/v3/about")
    assert call["query"] == {"fields": ["user(emailAddress)"]}


def test_an_error_answer_carries_googles_status_and_message(fake):
    fake.answers[("GET", "/drive/v3/files/doc-1")] = (
        403, {"error": {"code": 403, "message": "The user does not have sufficient permissions."}})
    with pytest.raises(google.Answered) as error:
        signed_in(fake).describe("doc-1")
    assert error.value.status == 403
    assert error.value.message == "The user does not have sufficient permissions."


def test_an_error_answer_that_is_not_json_still_gives_the_status(fake):
    fake.files["doc-1"] = None  # never reached
    session = signed_in(fake)

    def broken(method, url, headers, body, timeout):
        return 502, b"<html>Bad Gateway</html>"

    session.send = broken
    with pytest.raises(google.Answered) as error:
        session.describe("doc-1")
    assert error.value.status == 502
    assert error.value.message == "no message"


def test_a_good_answer_that_is_not_json_is_an_error_not_a_traceback(fake):
    session = signed_in(fake)
    session.send = lambda *a: (200, b"not json")
    with pytest.raises(google.Answered) as error:
        session.describe("doc-1")
    assert error.value.status == 200


def test_unreachable_passes_straight_through(fake):
    session = signed_in(fake)
    fake.unreachable.add("www.googleapis.com")
    with pytest.raises(google.Unreachable):
        session.describe("doc-1")


def test_exchange_trades_the_sign_in_code_for_tokens_and_keeps_the_access_token(fake):
    from tests.conftest import NEW_REFRESH_TOKEN, SIGN_IN_CODE

    session = google.Google(fake, 30)
    answer = session.exchange(
        CLIENT_ID, CLIENT_SECRET, SIGN_IN_CODE, "a-verifier", "http://127.0.0.1:5000")
    assert answer["refresh_token"] == NEW_REFRESH_TOKEN
    assert session.token == ACCESS_TOKEN
    assert fake.exchanged == {
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": SIGN_IN_CODE,
        "code_verifier": "a-verifier", "grant_type": "authorization_code",
        "redirect_uri": "http://127.0.0.1:5000",
    }


def test_a_refused_sign_in_code_is_a_refused_sign_in(fake):
    with pytest.raises(google.SignInRefused):
        google.Google(fake, 30).exchange(
            CLIENT_ID, CLIENT_SECRET, "wrong", "a-verifier", "http://127.0.0.1:5000")


def test_document_asks_the_docs_api_for_the_whole_description(fake):
    fake.add_document("doc-1", "An issue", ["folder-1"],
                      ["Hello.", [("Lead-in ", {"bold": True}), ("[INSIGHT]", {})]])
    answer = signed_in(fake).document("doc-1")
    call = fake.calls[-1]
    assert (call["method"], call["host"], call["path"]) == (
        "GET", "docs.googleapis.com", "/v1/documents/doc-1")
    assert call["query"] == {"includeTabsContent": ["true"]}
    assert answer["revisionId"] == "revision-1"
    assert [element["textRun"]["content"]
            for element in answer["body"]["content"][2]["paragraph"]["elements"]] == [
        "Lead-in ", "[INSIGHT]\n"]


def test_change_document_sends_the_requests_to_be_applied_only_at_the_revision_read(fake):
    fake.add_document("doc-1", "An issue", ["folder-1"], ["Dear [NAME],"])
    requests = [
        {"deleteContentRange": {"range": {"startIndex": 6, "endIndex": 12}}},
        {"insertText": {"location": {"index": 6}, "text": "reader"}},
    ]
    signed_in(fake).change_document("doc-1", requests, "revision-1")
    call = fake.calls[-1]
    assert (call["method"], call["host"], call["path"]) == (
        "POST", "docs.googleapis.com", "/v1/documents/doc-1:batchUpdate")
    assert json.loads(call["body"].decode("utf-8")) == {
        "requests": requests, "writeControl": {"requiredRevisionId": "revision-1"}}
    assert fake.paragraphs("doc-1") == [[("Dear reader,", {})]]


def test_comments_reads_every_page_a_hundred_at_a_time_naming_the_fields(fake):
    fake.add("doc", "Doc", DOC)
    fake.files["doc"]["comments"] = [{"id": "c%d" % n, "content": "n"} for n in range(205)]
    found = signed_in(fake).comments("doc")
    assert [c["id"] for c in found] == ["c%d" % n for n in range(205)]
    asked = [c for c in fake.calls if c["path"].endswith("/comments")]
    assert [c["query"].get("pageToken") for c in asked] == [None, ["100"], ["200"]]
    assert all(c["query"]["pageSize"] == ["100"] for c in asked)
    fields = asked[0]["query"]["fields"][0]
    for wanted in ("nextPageToken", "id", "author(displayName)", "content", "createdTime",
                   "resolved", "deleted", "quotedFileContent(value)", "assigneeEmailAddress",
                   "mentionedEmailAddresses", "replies(id,"):
        assert wanted in fields


def test_add_comment_sends_the_text_and_the_quoted_words_as_json_and_nothing_else(fake):
    fake.add("doc", "Doc", DOC)
    made = signed_in(fake).add_comment("doc", HOSTILE, "words " + HOSTILE)
    call = fake.calls[-1]
    assert (call["method"], call["raw_path"]) == ("POST", "/drive/v3/files/doc/comments")
    assert call["query"]["fields"] == ["id"]
    assert json.loads(call["body"].decode("utf-8")) == {
        "content": HOSTILE,
        "quotedFileContent": {"mimeType": "text/plain", "value": "words " + HOSTILE}}
    assert made == "comment-1"


def test_add_comment_with_no_quoted_words_sends_the_text_alone(fake):
    fake.add("doc", "Doc", DOC)
    made = signed_in(fake).add_comment("doc", HOSTILE)
    assert json.loads(fake.calls[-1]["body"].decode("utf-8")) == {"content": HOSTILE}
    assert made == "comment-1"


def test_upload_sends_the_name_and_the_folder_as_json_and_the_bytes_as_they_are(fake):
    fake.add("folder-1", "Uploads", FOLDER)
    data = b"\x89PNG\r\n\x1a\n--not-a-boundary \xff\x00 bytes"
    made = signed_in(fake).upload("folder-1", HOSTILE, "image/png", data)
    call = fake.calls[-1]
    assert (call["method"], call["host"], call["path"]) == (
        "POST", "www.googleapis.com", "/upload/drive/v3/files")
    assert call["query"]["uploadType"] == ["multipart"]
    assert call["headers"]["Content-Type"].startswith("multipart/related; boundary=")
    entry = fake.files[made["id"]]
    assert (entry["name"], entry["parents"], entry["mimeType"], entry["data"]) == (
        HOSTILE, ["folder-1"], "image/png", data)
    assert made["webViewLink"] == fake.link(made["id"])


def test_the_upload_boundary_is_never_in_the_bytes(fake, monkeypatch):
    fake.add("folder-1", "Uploads", FOLDER)
    boundaries = iter(["aaaa", "bbbb"])
    monkeypatch.setattr(google, "_boundary", lambda: next(boundaries))
    made = signed_in(fake).upload("folder-1", "x.png", "image/png", b"has aaaa in it")
    assert fake.calls[-1]["headers"]["Content-Type"] == "multipart/related; boundary=bbbb"
    assert fake.files[made["id"]]["data"] == b"has aaaa in it"


def test_share_with_anyone_asks_for_readers_and_gives_back_the_sharings_id(fake):
    fake.add("file-1", "x.png", "image/png")
    shared = signed_in(fake).share_with_anyone("file-1")
    call = fake.calls[-1]
    assert (call["method"], call["path"]) == ("POST", "/drive/v3/files/file-1/permissions")
    assert json.loads(call["body"].decode("utf-8")) == {"type": "anyone", "role": "reader"}
    assert fake.files["file-1"]["permissions"] == [
        {"id": shared, "type": "anyone", "role": "reader"}]


def test_unshare_deletes_that_one_sharing_and_takes_googles_empty_answer(fake):
    fake.add("file-1", "x.png", "image/png")
    session = signed_in(fake)
    shared = session.share_with_anyone("file-1")
    assert session.unshare("file-1", shared) is None
    call = fake.calls[-1]
    assert (call["method"], call["path"]) == (
        "DELETE", "/drive/v3/files/file-1/permissions/%s" % shared)
    assert fake.files["file-1"]["permissions"] == []




@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("status,body", [(500, b""), (503, b"<html>"), (408, b""), (499, b""), (302, b""),
                                         (200, b"not JSON"), (200, b"[]")])
def test_a_write_whose_answer_does_not_say_whether_it_was_done_is_not_a_refusal(
        fake, status, body):
    session = signed_in(fake)
    session.send = lambda *a: (status, body)
    with pytest.raises(google.Unreachable) as raised:
        session.change_document("doc-1", [], "revision-1")
    assert isinstance(raised.value, google.Unsaid)
    assert str(status) in str(raised.value)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 429])
def test_a_write_google_refuses_is_told_with_its_words(fake, status):
    session = signed_in(fake)
    session.send = lambda *a: (status, b'{"error": {"message": "No."}}')
    with pytest.raises(google.Answered) as raised:
        session.change_document("doc-1", [], "revision-1")
    assert (raised.value.status, raised.value.message) == (status, "No.")


def test_sharings_are_a_files_permissions_from_every_page(fake):
    session = signed_in(fake)
    pages = {None: {"permissions": [{"id": "1", "type": "user"}], "nextPageToken": "two"},
             "two": {"permissions": [{"id": "2", "type": "anyone"}]}}
    asked = []

    def send(method, url, headers, body, timeout):
        query = parse_qs(urlsplit(url).query)
        asked.append((method, urlsplit(url).path, query["fields"]))
        return 200, json.dumps(pages[query.get("pageToken", [None])[0]]).encode()

    session.send = send
    assert session.sharings("a/file") == [{"id": "1", "type": "user"}, {"id": "2", "type": "anyone"}]
    assert asked == [("GET", "/drive/v3/files/a%2Ffile/permissions",
                      ["nextPageToken,permissions(id,type)"])] * 2


def test_a_list_of_sharings_that_is_not_there_is_an_error_and_not_none(fake):
    session = signed_in(fake)
    session.send = lambda *a: (200, b"{}")
    with pytest.raises(google.Answered):
        session.sharings("file-1")


def test_unshare_that_google_refuses_is_an_error(fake):
    session = signed_in(fake)
    session.send = lambda *a: (403, b"{}")
    with pytest.raises(google.Answered) as raised:
        session.unshare("file-1", "permission-1")
    assert raised.value.status == 403


def test_a_sharing_already_gone_is_taken_back(fake):
    fake.add("file-1", "x.png", "image/png")
    assert signed_in(fake).unshare("file-1", "no-such-sharing") is None


def test_a_document_is_read_with_the_names_of_its_tabs_and_what_the_first_holds(fake):
    fake.add_document("doc-1", "An issue", ["folder-1"], ["Hello."])
    fake.files["doc-1"]["tabs"] = [
        ("t.0", "One", [("t.1", "One and a half", [("t.2", "Deeper")])]), ("t.3", "Two")]
    answer = signed_in(fake).document("doc-1")
    assert answer["tabs"] == [("t.0", "One"), ("t.1", "One and a half"), ("t.2", "Deeper"),
                              ("t.3", "Two")]
    assert answer["title"] == "An issue" and answer["revisionId"] == "revision-1"
    assert answer["body"]["content"][1]["paragraph"]["elements"][0]["textRun"]["content"] == (
        "Hello.\n")


@pytest.mark.parametrize("revision", [None, ""])
def test_a_change_with_no_revision_is_never_sent(fake, revision):
    fake.add_document("doc-1", "An issue", ["folder-1"], ["Hello."])
    session = signed_in(fake)
    with pytest.raises(ValueError):
        session.change_document("doc-1", [], revision)
    assert fake.writes() == []


def test_a_document_described_without_its_tabs_is_an_error_and_not_an_empty_document(fake):
    session = signed_in(fake)
    session.send = lambda *a: (200, b'{"documentId": "doc-1"}')
    with pytest.raises(google.Answered) as raised:
        session.document("doc-1")
    assert "without the document's tabs" in str(raised.value)

"""The calls the tools make to Google, over HTTPS with the standard library and nothing else.

From online-publishing-tools (its publishingtools/google.py as of 1 November 2026), without the mail calls.

Every call goes through one `send(method, url, headers, body, timeout)` function, which
returns (status, body bytes) or raises Unreachable. The commands use `https_send`; the tests
put a stand-in in its place. Ids, names and text are data: they are percent-encoded into an
address or JSON-encoded into a body, never pasted in as they are.
"""
import http.client
import json
import secrets
import urllib.error
import urllib.request
from collections import namedtuple
from urllib.parse import quote, urlencode

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
# Google Docs, and the whole of the account's Drive: the narrower drive.file reaches only
# files this client made itself (found by online-publishing-tools, October 2026). No mail.
SCOPES = (
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive",
)
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
DOCS = "https://docs.googleapis.com/v1"
DOC_TYPE = "application/vnd.google-apps.document"
FOLDER_TYPE = "application/vnd.google-apps.folder"
GAVE_UP = (408, 499)  # answers that say only that somebody stopped waiting

Tab = namedtuple("Tab", "id title")


class Unreachable(Exception):
    """Google could not be reached, or did not answer in time: what was asked may or may not have been
    done."""


class Unsaid(Unreachable):
    """Google answered a write without saying whether it was done: it may or may not have been."""


class Answered(Exception):
    """Google answered with an error: a refusal, if it was asked to write. Carries its status and
    its own message; limited says that it was asked too much, which it tells with a 403 too."""

    def __init__(self, status, message, limited=False):
        super().__init__("%d: %s" % (status, message))
        self.status = status
        self.message = message
        self.limited = limited


class SignInRefused(Exception):
    """Google refused the client or the token."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, not somewhere to follow with the access token."""

    def redirect_request(self, *args, **kwargs):
        return None


def https_send(method, url, headers, body, timeout):
    """Send one request. Returns (status, body); an error status is returned, not raised."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        try:
            with opener.open(request, timeout=timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()  # reading it can fail as reading any answer can
    except (urllib.error.URLError, OSError) as error:
        raise Unreachable(str(getattr(error, "reason", error)))
    except http.client.HTTPException as error:
        raise Unreachable("its answer was cut short or garbled (%r)" % error)


def _boundary():
    """A boundary between the parts of an upload: random, so it is next to never in the bytes."""
    return "google-docs-tools-" + secrets.token_hex(16)


def _json(status, body):
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        return None


def _message(answer):
    """Google's own words for an error, from either of the two shapes it uses."""
    error = answer.get("error") if isinstance(answer, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    if isinstance(error, str):
        described = answer.get("error_description")
        return "%s (%s)" % (error, described) if isinstance(described, str) else error
    return "no message"


def _limited(answer):
    """Whether an error from Drive is one of its limits: rateLimitExceeded, userRateLimitExceeded and
    their like (its page on errors, read 25 December 2026)."""
    error = answer.get("error") if isinstance(answer, dict) else None
    causes = error.get("errors") if isinstance(error, dict) else None
    return any("LimitExceeded" in str(cause.get("reason")) for cause in causes or []
               if isinstance(cause, dict))


def _tabs(described):
    """A document's tabs as a flat list."""
    found = []
    for tab in described:
        about = tab["tabProperties"]
        found.append(Tab(about["tabId"], about.get("title", "")))
        found += _tabs(tab.get("childTabs", []))
    return found


class Google:
    """One signed-in conversation with Google."""

    def __init__(self, send, timeout):
        self.send = send
        self.timeout = timeout
        self.token = None

    def _token_call(self, form):
        status, body = self.send(
            "POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
            urlencode(form).encode("ascii"), self.timeout,
        )
        answer = _json(status, body)
        if status in (400, 401):
            raise SignInRefused(_message(answer))
        if status != 200 or not isinstance(answer, dict) or not answer.get("access_token"):
            raise Answered(status, _message(answer))
        return answer

    def refresh(self, client_id, client_secret, refresh_token):
        """Trade the refresh token for an access token, kept for the calls that follow."""
        answer = self._token_call({
            "client_id": client_id, "client_secret": client_secret,
            "refresh_token": refresh_token, "grant_type": "refresh_token",
        })
        self.token = answer["access_token"]

    def exchange(self, client_id, client_secret, code, verifier, redirect_uri):
        """Trade a browser sign-in's code for tokens. Returns Google's answer, tokens and all."""
        answer = self._token_call({
            "client_id": client_id, "client_secret": client_secret, "code": code,
            "code_verifier": verifier, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        })
        self.token = answer["access_token"]
        return answer

    def _call(self, method, url, query=None, body=None, missing_is_none=False,
              parts=None):
        """parts, for an upload: (the content type, the bytes) sent as they are."""
        headers = {"Authorization": "Bearer %s" % self.token}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(body).encode("utf-8")
        if parts is not None:
            headers["Content-Type"], data = parts
        if query:
            url = url + "?" + urlencode(query)
        status, answered = self.send(method, url, headers, data, self.timeout)
        if status == 404 and missing_is_none:
            return None
        if status == 204 and method == "DELETE":
            return None
        answer = _json(status, answered)
        if status == 200 and isinstance(answer, dict):
            return answer
        message = "an answer that is not JSON" if status == 200 else _message(answer)
        refused = 400 <= status < 500 and status not in GAVE_UP
        if method != "GET" and not refused:
            raise Unsaid("%d (%s)" % (status, message.rstrip(".")))
        raise Answered(status, message, _limited(answer))

    def describe(self, file_id):
        """A file's id, name, kind, whether it is in the bin and its link; None if Google has no
        such file."""
        return self._call(
            "GET", "%s/files/%s" % (DRIVE, quote(file_id, safe="")),
            {"fields": "id,name,mimeType,trashed,webViewLink"}, missing_is_none=True,
        )

    def document(self, document_id, view=None):
        """A document as the Docs API describes it: its revision (only for an account that may edit
        it) and every piece of its body. Of a document with tabs, the first tab's; "tabs" is the Tab
        of each, in order, each before those under it. With a view, its pending suggestions are shown
        as that view mode of Google's says."""
        query = {"includeTabsContent": "true"}
        if view:
            query["suggestionsViewMode"] = view
        answer = self._call("GET", "%s/documents/%s" % (DOCS, quote(document_id, safe="")), query)
        if not answer.get("tabs"):
            raise Answered(200, "an answer without the document's tabs")
        first = answer["tabs"][0]["documentTab"]
        return dict(answer, tabs=_tabs(answer["tabs"]), **first)

    def change_document(self, document_id, requests, revision, suggest=False):
        """Apply requests to a document, all or none, and only if it is still at this revision;
        with suggest, as suggestions for its editors to accept or reject."""
        if not revision:  # Google takes none as "whatever it is now": see cli.writable
            raise ValueError("a change to a document needs the revision it was worked out from")
        control = {"requiredRevisionId": revision}
        if suggest:
            control["writeMode"] = "SUGGEST"
        return self._call(
            "POST", "%s/documents/%s:batchUpdate" % (DOCS, quote(document_id, safe="")),
            body={"requests": requests, "writeControl": control},
        )

    def comments(self, file_id):
        """Every comment on a file that is not deleted, replies and all, reading every page."""
        wanted = {
            "pageSize": 100,
            "fields": "nextPageToken,comments(id,author(displayName),content,createdTime,"
                      "resolved,deleted,quotedFileContent(value),assigneeEmailAddress,"
                      "mentionedEmailAddresses,replies(id,author(displayName),content,"
                      "createdTime,deleted,action))",
        }
        found = []
        while True:
            answer = self._call(
                "GET", "%s/files/%s/comments" % (DRIVE, quote(file_id, safe="")), wanted)
            found += answer.get("comments", [])
            if not answer.get("nextPageToken"):
                return found
            wanted = dict(wanted, pageToken=answer["nextPageToken"])

    def add_comment(self, file_id, text, quoted=None):
        """Add one comment to a file, about the quoted words if any; its id. Asked once, never
        again."""
        body = {"content": text}
        if quoted is not None:
            body["quotedFileContent"] = {"mimeType": "text/plain", "value": quoted}
        answer = self._call(
            "POST", "%s/files/%s/comments" % (DRIVE, quote(file_id, safe="")), {"fields": "id"},
            body=body,
        )
        return answer.get("id")

    def upload(self, folder_id, name, mime, data):
        """Upload bytes as a new file in a folder, which is always named: its id, name and link."""
        boundary = _boundary()
        while boundary.encode("ascii") in data:
            boundary = _boundary()
        meta = json.dumps({"name": name, "parents": [folder_id]}).encode("utf-8")
        mark = b"--" + boundary.encode("ascii")
        body = (mark + b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" + meta
                + b"\r\n" + mark + b"\r\nContent-Type: " + mime.encode("ascii") + b"\r\n\r\n"
                + data + b"\r\n" + mark + b"--\r\n")
        return self._call(
            "POST", UPLOAD, {"uploadType": "multipart", "fields": "id,name,webViewLink"},
            parts=("multipart/related; boundary=%s" % boundary, body))

    def share_with_anyone(self, file_id):
        """Let anyone with the link see a file; the id of that sharing, to take it back by."""
        answer = self._call(
            "POST", "%s/files/%s/permissions" % (DRIVE, quote(file_id, safe="")), {"fields": "id"},
            body={"type": "anyone", "role": "reader"})
        return answer.get("id")

    def sharings(self, file_id):
        """Everyone a file is shared with, reading every page: each sharing's id and its type, which
        is "anyone" for anyone with the link."""
        wanted, found = {"fields": "nextPageToken,permissions(id,type)"}, []
        while True:
            answer = self._call(
                "GET", "%s/files/%s/permissions" % (DRIVE, quote(file_id, safe="")), wanted)
            if "permissions" not in answer:
                raise Answered(200, "an answer without the list of sharings")
            found += answer["permissions"]
            if not answer.get("nextPageToken"):
                return found
            wanted = dict(wanted, pageToken=answer["nextPageToken"])

    def unshare(self, file_id, permission_id):
        """Take back one sharing of a file; one already gone is no error. Google answers 204, with
        nothing."""
        self._call("DELETE", "%s/files/%s/permissions/%s" % (
            DRIVE, quote(file_id, safe=""), quote(permission_id, safe="")), missing_is_none=True)

    def account(self):
        """The address of the Google account the access token belongs to."""
        answer = self._call("GET", DRIVE + "/about", {"fields": "user(emailAddress)"})
        return (answer.get("user") or {}).get("emailAddress", "")

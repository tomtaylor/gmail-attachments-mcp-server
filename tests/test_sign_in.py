"""Signing in, with only the HTTP requests to Google replaced."""

import json
import webbrowser
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests

from gmail_attachments_mcp_server import auth


class Google:
    """Answers the token exchange and profile requests."""

    def __init__(self):
        self.token_requests = []
        self.token_status = 200
        self.scope = auth.SCOPE

    def send(self, adapter, request, **kwargs):
        if request.url.startswith("https://oauth2.googleapis.com/token"):
            self.token_requests.append(parse_qs(request.body))
            status, body = self.token_status, {
                "access_token": "short",
                "refresh_token": "long",
                "expires_in": 3599,
                "token_type": "Bearer",
                "scope": self.scope,
            }
            if status != 200:
                body = {"error": "invalid_grant", "error_description": "Bad Request"}
        else:
            assert request.url == auth.PROFILE_URL
            status, body = 200, {"emailAddress": "me@example.com"}
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        response.request = request
        response.url = request.url
        return response


@pytest.fixture
def google(monkeypatch):
    google = Google()
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, "send", lambda self, *a, **k: google.send(self, *a, **k)
    )
    return google


@pytest.fixture
def client_secrets(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"installed": {
        "client_id": "client",
        "client_secret": "secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"],
    }}))
    return path


@pytest.fixture
def config_dir(tmp_path):
    return tmp_path / "config"


def person(capsys, *answers):
    """Someone who opens the printed link and pastes each answer in turn.

    An answer is text, or a dict of changes to the address Google redirects to.
    """
    answers = iter(answers)
    link = None

    def ask(prompt):
        nonlocal link
        for word in capsys.readouterr().out.split():
            if word.startswith("https://accounts.google.com/"):
                link = parse_qs(urlsplit(word).query)
        answer = next(answers)
        if isinstance(answer, dict):
            query = {"state": link["state"][0], "code": "4/abc", "scope": auth.SCOPE} | answer
            query = {k: v for k, v in query.items() if v is not None}
            return f"{link['redirect_uri'][0]}?{urlencode(query)}"
        return answer

    return ask


def test_pasting_the_address_signs_in(google, client_secrets, config_dir, capsys):
    ask = person(capsys, {})

    account = auth.sign_in(client_secrets, config_dir, use_browser=False, ask=ask)

    assert account == "me@example.com"
    assert auth.load_credentials(config_dir).refresh_token == "long"
    [request] = google.token_requests
    assert request["code"] == ["4/abc"]
    assert request["code_verifier"]
    assert urlsplit(request["redirect_uri"][0]).hostname == "127.0.0.1"


def test_quotes_and_spaces_around_the_address_are_ignored(google, client_secrets, config_dir, capsys):
    ask = person(capsys, {})

    auth.sign_in(client_secrets, config_dir, use_browser=False, ask=lambda p: f' "{ask(p)}" ')

    assert len(google.token_requests) == 1


def test_something_else_pasted_asks_again(google, client_secrets, config_dir, capsys):
    ask = person(capsys, "", "hello", "https://accounts.google.com/signin", {})

    auth.sign_in(client_secrets, config_dir, use_browser=False, ask=ask)

    assert len(google.token_requests) == 1


def test_an_address_from_another_attempt_is_refused(google, client_secrets, config_dir, capsys):
    ask = person(capsys, {"state": "from-elsewhere"})

    with pytest.raises(auth.AuthError, match="different sign-in"):
        auth.sign_in(client_secrets, config_dir, use_browser=False, ask=ask)

    assert google.token_requests == []


def test_declining_access_is_reported(google, client_secrets, config_dir, capsys):
    ask = person(capsys, {"code": None, "error": "access_denied"})

    with pytest.raises(auth.AuthError, match="access_denied"):
        auth.sign_in(client_secrets, config_dir, use_browser=False, ask=ask)

    assert not config_dir.exists()


def test_an_expired_code_is_reported(google, client_secrets, config_dir, capsys):
    google.token_status = 400

    with pytest.raises(auth.AuthError, match="invalid_grant"):
        auth.sign_in(client_secrets, config_dir, use_browser=False, ask=person(capsys, {}))


def test_no_more_input_is_reported(google, client_secrets, config_dir):
    def ask(prompt):
        raise EOFError

    with pytest.raises(auth.AuthError, match="cancelled"):
        auth.sign_in(client_secrets, config_dir, use_browser=False, ask=ask)


def test_a_machine_without_a_browser_asks_for_the_address(
    google, client_secrets, config_dir, capsys, monkeypatch
):
    def no_browser(name=None):
        raise webbrowser.Error("could not locate runnable browser")

    monkeypatch.setattr(webbrowser, "get", no_browser)

    account = auth.sign_in(client_secrets, config_dir, ask=person(capsys, {}))

    assert account == "me@example.com"

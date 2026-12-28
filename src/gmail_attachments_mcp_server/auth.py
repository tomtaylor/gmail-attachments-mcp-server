"""Google sign-in, and storing the resulting credentials."""

import json
import os
import secrets
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from oauthlib.oauth2 import MismatchingStateError, OAuth2Error

from .errors import AgentError

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
# Desktop clients may use any port. Nothing listens on this one.
ELSEWHERE_REDIRECT = "http://127.0.0.1:58627/"
SIGN_IN_HELP = (
    "Ask the user to run this in their own terminal: "
    "gmail-attachments-mcp-server auth --client-secrets <file>"
)


class AuthError(AgentError):
    """A sign-in problem. The message is safe to show to the agent."""


class ClientSecretsError(ValueError):
    """The OAuth client file can't be used."""


def default_config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "gmail-attachments-mcp-server"


def check_config_is_private(config_dir: Path, download_dir: Path) -> None:
    """Refuse to keep credentials where a sandboxed agent could read them."""
    if config_dir.resolve().is_relative_to(download_dir.resolve()):
        raise ValueError("the config directory must not be inside the download directory")


def save_credentials(config_dir: Path, credentials: Credentials) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    config_dir.chmod(0o700)
    # The short-lived access token is left out: it's fetched again when needed.
    content = credentials.to_json(strip=["token", "expiry"])
    temporary = config_dir / f".{secrets.token_hex(8)}.tmp"
    file = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with open(file, "w") as stream:
            stream.write(content)
        temporary.replace(config_dir / "token.json")
    except BaseException:
        temporary.unlink()
        raise


def load_credentials(config_dir: Path) -> Credentials:
    try:
        info = json.loads((config_dir / "token.json").read_text())
        return Credentials.from_authorized_user_info(info).with_account(
            info.get("account", "")
        )
    except FileNotFoundError:
        raise AuthError(f"Not signed in to Gmail. {SIGN_IN_HELP}") from None
    except (ValueError, TypeError, AttributeError):
        raise AuthError(f"The saved Gmail sign-in is damaged. {SIGN_IN_HELP}") from None


def sign_in(
    client_secrets: Path,
    config_dir: Path,
    use_browser: bool = True,
    ask: Callable[[str], str] = input,
) -> str:
    """Sign in to Google and return the account's address.

    Without a browser on this machine, the user opens a link on another one and
    pastes back the address it ends up at. `ask` prompts for that.
    """
    try:
        info = json.loads(client_secrets.read_text())
        if "installed" not in info:
            raise ValueError("not a Desktop client")
        flow = InstalledAppFlow.from_client_config(info, [SCOPE])
    except (OSError, ValueError, TypeError) as error:
        raise ClientSecretsError(
            f"{client_secrets} isn't a usable Desktop OAuth client file: {error}"
        ) from None
    try:
        if use_browser and _has_browser():
            flow.run_local_server(
                port=0,
                authorization_prompt_message="Sign in with your browser. If it "
                "doesn't open, press Ctrl-C and use --no-browser, or go to:\n{url}",
                success_message="Signed in. You can close this window.",
            )
        else:
            _sign_in_elsewhere(flow, ask)
    except MismatchingStateError:
        raise AuthError(
            "That address belongs to a different sign-in. Run this again and use "
            "the new link"
        ) from None
    except OAuth2Error as error:
        raise AuthError(f"Google didn't complete the sign-in: {error}") from None

    credentials = flow.credentials
    response = AuthorizedSession(credentials).get(PROFILE_URL, timeout=30)
    if not response.ok:
        message = response.json().get("error", {}).get("message", response.reason)
        raise AuthError(f"Signed in, but Gmail refused access: {message}")
    account = response.json()["emailAddress"]
    save_credentials(config_dir, credentials.with_account(account))
    return account


def _has_browser() -> bool:
    try:
        webbrowser.get()
    except webbrowser.Error:
        return False
    return True


def _sign_in_elsewhere(flow: InstalledAppFlow, ask: Callable[[str], str]) -> None:
    """Sign in using a browser on another machine.

    Google has withdrawn its copy-a-code page, and its flow for devices without
    a browser doesn't allow Gmail access. So this sends the browser to a local
    address where nothing is listening. The page fails to load, but its address
    contains the code we need.
    """
    flow.redirect_uri = ELSEWHERE_REDIRECT
    url, _ = flow.authorization_url()
    print(
        f"1. Open this link in a browser on any computer:\n\n{url}\n\n"
        "2. Approve access. You'll then reach a page that fails to load, which is\n"
        f"   expected. Its address starts with {ELSEWHERE_REDIRECT}\n"
        "3. Copy that page's whole address and paste it here.\n"
    )
    while True:
        try:
            address = ask("Address: ").strip().strip("'\"")
        except EOFError:
            raise AuthError("Sign-in cancelled") from None
        query = parse_qs(urlsplit(address).query)
        if address.startswith(ELSEWHERE_REDIRECT) and ("code" in query or "error" in query):
            break
        print(f"That isn't it. The address should start with {ELSEWHERE_REDIRECT}?")
    # oauthlib insists on https, though this address never leaves the machine.
    flow.fetch_token(authorization_response=address.replace("http:", "https:", 1))

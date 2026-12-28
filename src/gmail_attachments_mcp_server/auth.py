"""Google sign-in, and storing the resulting credentials."""

import json
import os
import secrets
from collections.abc import Mapping
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .errors import AgentError

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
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


def sign_in(client_secrets: Path, config_dir: Path) -> str:
    """Sign in through the browser and return the account's address."""
    try:
        info = json.loads(client_secrets.read_text())
        if "installed" not in info:
            raise ValueError("not a Desktop client")
        flow = InstalledAppFlow.from_client_config(info, [SCOPE])
    except (OSError, ValueError, TypeError) as error:
        raise ClientSecretsError(
            f"{client_secrets} isn't a usable Desktop OAuth client file: {error}"
        ) from None
    credentials = flow.run_local_server(
        port=0,
        authorization_prompt_message="Sign in with your browser. If it doesn't open, go to:\n{url}",
        success_message="Signed in. You can close this window.",
    )
    response = AuthorizedSession(credentials).get(PROFILE_URL, timeout=30)
    if not response.ok:
        message = response.json().get("error", {}).get("message", response.reason)
        raise AuthError(f"Signed in, but Gmail refused access: {message}")
    account = response.json()["emailAddress"]
    save_credentials(config_dir, credentials.with_account(account))
    return account

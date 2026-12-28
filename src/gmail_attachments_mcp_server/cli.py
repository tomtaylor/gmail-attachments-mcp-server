"""Command line entry point."""

import argparse
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession

from . import auth
from .gmail import GmailClient
from .server import create_server
from .storage import AttachmentStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gmail-attachments-mcp-server",
        description="MCP server for viewing and downloading Gmail attachments. "
        "Run `auth` once to sign in, then run without a command to start the server.",
    )
    parser.add_argument(
        "--download-dir",
        help="directory to write attachments to (env: GMAIL_ATTACHMENTS_DOWNLOAD_DIR)",
    )
    parser.add_argument(
        "--agent-dir",
        help="the same directory as the agent sees it, if different "
        "(env: GMAIL_ATTACHMENTS_AGENT_DIR)",
    )
    config_help = (
        "where the Gmail sign-in is kept (env: GMAIL_ATTACHMENTS_CONFIG_DIR; "
        "default: ~/.config/gmail-attachments-mcp-server)"
    )
    parser.add_argument("--config-dir", help=config_help)

    commands = parser.add_subparsers(dest="command", metavar="command")
    auth_parser = commands.add_parser("auth", help="sign in to Gmail in your browser")
    auth_parser.add_argument(
        "--client-secrets",
        required=True,
        type=Path,
        help="JSON file for a Desktop OAuth client, from the Google Cloud console",
    )
    auth_parser.add_argument(
        "--no-browser",
        action="store_true",
        help="sign in using a browser on another computer, for example over SSH",
    )
    # Accepted after `auth` too. Without SUPPRESS, leaving it out here would
    # overwrite a value given before `auth`.
    auth_parser.add_argument(
        "--config-dir", default=argparse.SUPPRESS, help=config_help
    )
    return parser


def main(
    argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ
) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = args.config_dir or env.get("GMAIL_ATTACHMENTS_CONFIG_DIR")
    config_dir = Path(config).expanduser() if config else auth.default_config_dir(env)

    if args.command == "auth":
        _sign_in(
            parser, args.client_secrets.expanduser(), config_dir, not args.no_browser
        )
        return

    download = args.download_dir or env.get("GMAIL_ATTACHMENTS_DOWNLOAD_DIR")
    if not download:
        parser.error("--download-dir is required")
    download_dir = Path(download).expanduser()
    agent_dir = args.agent_dir or env.get("GMAIL_ATTACHMENTS_AGENT_DIR")
    try:
        auth.check_config_is_private(config_dir, download_dir)
        run_server(download_dir, agent_dir, config_dir)
    except ValueError as error:
        parser.error(str(error))


def run_server(download_dir: Path, agent_dir: str | None, config_dir: Path) -> None:
    store = AttachmentStore(download_dir, agent_dir)
    gmail = GmailClient(lambda: AuthorizedSession(auth.load_credentials(config_dir)))
    create_server(gmail, store).run("stdio")


def _sign_in(
    parser: argparse.ArgumentParser,
    client_secrets: Path,
    config_dir: Path,
    use_browser: bool,
) -> None:
    try:
        account = auth.sign_in(client_secrets, config_dir, use_browser=use_browser)
    except auth.ClientSecretsError as error:
        parser.error(str(error))
    except auth.AuthError as error:
        parser.exit(1, f"{error}\n")
    print(f"Signed in as {account}")

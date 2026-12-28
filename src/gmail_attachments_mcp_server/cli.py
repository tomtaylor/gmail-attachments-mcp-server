"""Command line entry point."""

import argparse
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gmail-attachments-mcp-server",
        description="MCP server for viewing and downloading Gmail attachments.",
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
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    build_parser().parse_args(argv)

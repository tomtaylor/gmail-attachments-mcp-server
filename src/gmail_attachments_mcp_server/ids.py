"""Checking IDs from the agent before they go into a URL or a path."""

import re

from .errors import AgentError


class InvalidId(AgentError):
    pass


def check_message_id(message_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", message_id):
        raise InvalidId("Invalid message ID")


def check_part_id(part_id: str) -> None:
    if not re.fullmatch(r"([0-9]+(\.[0-9]+)*)?", part_id) or len(part_id) > 64:
        raise InvalidId("Invalid part ID")

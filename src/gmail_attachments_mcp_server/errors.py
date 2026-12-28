"""Errors whose messages are safe to show to the agent."""

from mcp.server.mcpserver.exceptions import ToolError


class AgentError(ToolError):
    """A failure to report to the agent.

    The SDK passes a ToolError's message to the agent, and hides the message of
    any other exception. Never put a host path in one of these.
    """

"""MCP tools for Claude Code session management."""

from typing import Any

from openbase_coder_mcp.mcp_utils import mcp_tool
from openbase_coder_mcp.session_manager import get_session_manager


@mcp_tool()
async def create_session(
    directory: str, session_id: str | None = None
) -> dict[str, Any]:
    """Create a new Claude Code session in the specified directory.

    Args:
        directory: The working directory for the session.
        session_id: Optional custom session ID. Auto-generated if not provided.

    Returns:
        Session info with session_id and directory.
    """
    manager = get_session_manager()
    session = await manager.create_session(directory, session_id)
    return {"session_id": session.session_id, "directory": session.directory}


@mcp_tool()
async def send_message(session_id: str, message: str) -> dict[str, Any]:
    """Send a message to a Claude Code session (non-blocking).

    This starts a new run in the session and returns immediately.
    Use get_session_state to check for results later.

    Args:
        session_id: The session to send the message to.
        message: The prompt/message to send to Claude Code.

    Returns:
        The run_id for tracking this execution.
    """
    manager = get_session_manager()
    run_id = await manager.send_message(session_id, message)
    return {"run_id": run_id, "status": "started"}


@mcp_tool()
async def get_session_state(session_id: str) -> dict[str, Any]:
    """Get the current state, status, and output of a Claude Code session.

    Args:
        session_id: The session ID to query.

    Returns:
        Full session state including status and output.
    """
    manager = get_session_manager()
    session = await manager.get_session_state(session_id)
    if session is None:
        return {"error": f"Session {session_id} not found"}
    return session.model_dump(mode="json")


@mcp_tool()
async def interrupt_run(session_id: str) -> dict[str, Any]:
    """Interrupt and kill the current run in a Claude Code session.

    Args:
        session_id: The session to interrupt.

    Returns:
        Whether the interrupt was successful.
    """
    manager = get_session_manager()
    success = await manager.interrupt_run(session_id)
    return {"success": success}


@mcp_tool()
async def close_session(session_id: str) -> dict[str, Any]:
    """Close a Claude Code session and terminate any running process.

    Args:
        session_id: The session ID to close.

    Returns:
        Whether the close was successful.
    """
    manager = get_session_manager()
    success = await manager.close_session(session_id)
    return {"success": success}


@mcp_tool()
async def list_sessions() -> dict[str, Any]:
    """List all active Claude Code sessions with their current states.

    Returns:
        List of all session states.
    """
    manager = get_session_manager()
    sessions = await manager.list_sessions()
    return {"sessions": [s.model_dump(mode="json") for s in sessions]}

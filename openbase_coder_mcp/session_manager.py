"""Claude Code Session Manager for managing CLI sessions."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import uuid
from datetime import datetime
from pathlib import Path

from .models import RunInfo, SessionInfo, SessionStatus

logger = logging.getLogger(__name__)


def parse_stream_json_output(raw_output: str) -> str:
    """Parse stream-json output and extract meaningful text content.

    Args:
        raw_output: Raw stream-json output from Claude CLI.

    Returns:
        Extracted text content from assistant messages.
    """
    text_parts: list[str] = []
    result_text: str | None = None

    for line in raw_output.strip().split("\n"):
        if not line.strip():
            continue

        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue

        msg_type = data.get("type")

        # Extract text from assistant messages
        if msg_type == "assistant":
            message = data.get("message", {})
            content = message.get("content", [])
            for item in content:
                if item.get("type") == "text":
                    text = item.get("text", "").strip()
                    if text:
                        text_parts.append(text)

        # Extract final result
        elif msg_type == "result":
            result_text = data.get("result", "")
            # Also check for subtype=success with result field
            if not result_text:
                result_text = data.get("text", "")

    # Combine: prefer result if available, otherwise join text parts
    if result_text:
        return result_text
    elif text_parts:
        return "\n\n".join(text_parts)
    else:
        return "(No text output captured)"


class ClaudeCodeSessionManager:
    """Manages multiple Claude Code CLI sessions."""

    def __init__(
        self,
        claude_path: str | None = None,
        mcp_config_path: str | None = None,
    ):
        """Initialize the session manager.

        Args:
            claude_path: Path to Claude CLI executable.
                        Defaults to ~/.local/bin/claude
            mcp_config_path: Path to MCP config file, if any.
        """
        self.claude_path = claude_path or str(Path.home() / ".local" / "bin" / "claude")
        self.mcp_config_path = mcp_config_path
        self.langgraph_url = os.environ.get("LANGGRAPH_DEPLOYMENT_URL")
        self._sessions: dict[str, SessionInfo] = {}
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._output_tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def create_session(
        self,
        directory: str,
        session_id: str | None = None,
    ) -> SessionInfo:
        """Create a new Claude Code session.

        Args:
            directory: Working directory for the session.
            session_id: Optional custom session ID.

        Returns:
            SessionInfo for the new session.

        Raises:
            ValueError: If session_id already exists.
        """
        async with self._lock:
            if session_id is None:
                session_id = str(uuid.uuid4())  # Full UUID required by Claude CLI

            if session_id in self._sessions:
                raise ValueError(f"Session {session_id} already exists")

            # Expand and validate directory
            expanded_dir = os.path.expanduser(directory)
            if not os.path.isdir(expanded_dir):
                raise ValueError(f"Directory does not exist: {expanded_dir}")

            session = SessionInfo(
                session_id=session_id,
                directory=expanded_dir,
            )
            self._sessions[session_id] = session
            return session

    async def close_session(self, session_id: str) -> bool:
        """Close a session and kill any running process.

        Args:
            session_id: The session ID to close.

        Returns:
            True if session was closed, False if not found.
        """
        async with self._lock:
            if session_id not in self._sessions:
                return False

            # Kill any running process
            await self._kill_process(session_id)

            # Cancel output task if running
            if session_id in self._output_tasks:
                self._output_tasks[session_id].cancel()
                try:
                    await self._output_tasks[session_id]
                except asyncio.CancelledError:
                    pass
                del self._output_tasks[session_id]

            del self._sessions[session_id]
            return True

    async def send_message(
        self,
        session_id: str,
        message: str,
    ) -> str:
        """Send a message to a session (non-blocking).

        Args:
            session_id: The session to send to.
            message: The message/prompt to send.

        Returns:
            The run_id for this execution.

        Raises:
            ValueError: If session not found or already running.
        """
        async with self._lock:
            if session_id not in self._sessions:
                raise ValueError(f"Session {session_id} not found")

            session = self._sessions[session_id]

            if session.current_run is not None:
                raise ValueError(
                    f"Session {session_id} already has a running process. "
                    "Interrupt it first or wait for completion."
                )

            run_id = str(uuid.uuid4())[:8]
            run_info = RunInfo(
                run_id=run_id,
                started_at=datetime.now(),
                status=SessionStatus.running,
                message=message,
            )
            session.current_run = run_info

            # Build command and spawn process
            cmd = self._build_command(session, message)
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=session.directory,
            )
            self._processes[session_id] = process

            # Start background output accumulation
            task = asyncio.create_task(self._accumulate_output(session_id, process))
            self._output_tasks[session_id] = task

            return run_id

    async def get_session_state(self, session_id: str) -> SessionInfo | None:
        """Get the current state of a session.

        Args:
            session_id: The session ID to query.

        Returns:
            SessionInfo or None if not found.
        """
        async with self._lock:
            if session_id not in self._sessions:
                return None
            # Return a copy to avoid race conditions
            return self._sessions[session_id].model_copy(deep=True)

    async def interrupt_run(self, session_id: str) -> bool:
        """Interrupt the current run in a session.

        Args:
            session_id: The session to interrupt.

        Returns:
            True if a process was interrupted, False otherwise.
        """
        async with self._lock:
            if session_id not in self._sessions:
                return False

            return await self._kill_process(session_id)

    async def list_sessions(self) -> list[SessionInfo]:
        """List all active sessions.

        Returns:
            List of SessionInfo objects.
        """
        async with self._lock:
            return [s.model_copy(deep=True) for s in self._sessions.values()]

    async def set_thread_id(self, session_id: str, thread_id: str) -> None:
        """Associate a LangGraph thread_id with a session.

        Args:
            session_id: The session to update.
            thread_id: The LangGraph thread ID for notifications.
        """
        async with self._lock:
            if session_id in self._sessions:
                self._sessions[session_id].thread_id = thread_id

    async def _notify_run_completed(
        self,
        session_id: str,
        run_info: RunInfo,
    ) -> None:
        """Submit completion message to LangGraph thread.

        Args:
            session_id: The session that completed.
            run_info: Information about the completed run.
        """
        if not self.langgraph_url:
            return

        async with self._lock:
            session = self._sessions.get(session_id)
            if not session or not session.thread_id:
                return
            thread_id = session.thread_id

        try:
            from langgraph_sdk import get_client

            client = get_client(url=self.langgraph_url)
            status = "completed" if run_info.return_code == 0 else "error"
            message = (
                f"[Run {run_info.run_id} {status}]\n"
                f"Return code: {run_info.return_code}\n"
                f"Output:\n{run_info.accumulated_output[:2000]}"
            )

            await client.threads.runs.create(
                thread_id=thread_id,
                assistant_id="coder",
                input={"messages": [{"role": "user", "content": message}]},
            )
        except Exception as e:
            # Log but don't fail - notification is best-effort
            logger.warning(f"Failed to notify thread: {e}")

    def _build_command(
        self,
        session: SessionInfo,
        message: str,
    ) -> list[str]:
        """Build the Claude CLI command.

        Args:
            session: The session info.
            message: The message to send.

        Returns:
            Command as list of strings.
        """
        cmd = [self.claude_path]

        # Add session handling - use --session-id for first run, --resume for subsequent
        if session.run_history:
            cmd.extend(["--resume", session.session_id])
        else:
            cmd.extend(["--session-id", session.session_id])

        # Add the prompt
        cmd.extend(["-p", message])

        # Add output format (--verbose is required with stream-json when using -p)
        cmd.extend(["--output-format", "stream-json", "--verbose"])

        # Add MCP config if specified
        if self.mcp_config_path:
            cmd.extend(["--mcp-config", self.mcp_config_path])

        return cmd

    async def _accumulate_output(
        self,
        session_id: str,
        process: asyncio.subprocess.Process,
    ) -> None:
        """Accumulate output from a running process.

        Args:
            session_id: The session ID.
            process: The subprocess to read from.
        """
        try:
            stdout_data = b""
            stderr_data = b""

            # Read stdout and stderr concurrently
            async def read_stdout():
                nonlocal stdout_data
                if process.stdout:
                    stdout_data = await process.stdout.read()

            async def read_stderr():
                nonlocal stderr_data
                if process.stderr:
                    stderr_data = await process.stderr.read()

            await asyncio.gather(read_stdout(), read_stderr())

            # Wait for process to complete
            return_code = await process.wait()

            # Update session state
            run_info_for_notification: RunInfo | None = None
            raw_output = stdout_data.decode("utf-8", errors="replace")
            parsed_output = parse_stream_json_output(raw_output)

            async with self._lock:
                if session_id in self._sessions:
                    session = self._sessions[session_id]
                    if session.current_run:
                        # Store parsed output for easy consumption
                        session.current_run.accumulated_output = parsed_output
                        session.current_run.accumulated_stderr = stderr_data.decode(
                            "utf-8", errors="replace"
                        )
                        session.current_run.return_code = return_code
                        session.current_run.completed_at = datetime.now()
                        session.current_run.status = (
                            SessionStatus.completed
                            if return_code == 0
                            else SessionStatus.error
                        )

                        # Move to history
                        session.run_history.append(session.current_run)
                        run_info_for_notification = session.current_run
                        session.current_run = None

                # Clean up process reference
                if session_id in self._processes:
                    del self._processes[session_id]

            # Notify LangGraph thread if configured
            if run_info_for_notification:
                try:
                    await self._notify_run_completed(
                        session_id, run_info_for_notification
                    )
                except Exception:
                    logger.exception("Failed to notify run completion")

        except asyncio.CancelledError:
            # Task was cancelled, clean up
            async with self._lock:
                if session_id in self._processes:
                    del self._processes[session_id]
            raise

    async def _kill_process(self, session_id: str) -> bool:
        """Kill a running process for a session.

        Args:
            session_id: The session ID.

        Returns:
            True if a process was killed.
        """
        if session_id not in self._processes:
            return False

        process = self._processes[session_id]

        # Try graceful termination first
        try:
            process.send_signal(signal.SIGTERM)
            try:
                await asyncio.wait_for(process.wait(), timeout=5.0)
            except TimeoutError:
                # Force kill if termination didn't work
                process.kill()
                await process.wait()
        except ProcessLookupError:
            # Process already dead
            pass

        # Update session state
        if session_id in self._sessions:
            session = self._sessions[session_id]
            if session.current_run:
                session.current_run.status = SessionStatus.error
                session.current_run.completed_at = datetime.now()
                session.current_run.return_code = -1
                session.run_history.append(session.current_run)
                session.current_run = None

        if session_id in self._processes:
            del self._processes[session_id]

        return True


# Module-level singleton
_session_manager: ClaudeCodeSessionManager | None = None


def get_session_manager() -> ClaudeCodeSessionManager:
    """Get the singleton session manager instance.

    Returns:
        The ClaudeCodeSessionManager singleton.
    """
    global _session_manager
    if _session_manager is None:
        _session_manager = ClaudeCodeSessionManager()
    return _session_manager

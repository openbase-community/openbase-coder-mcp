"""Pydantic models for Claude Code session and run state."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class SessionStatus(str, Enum):
    """Status of a Claude Code session."""

    idle = "idle"
    running = "running"
    completed = "completed"
    error = "error"


class RunInfo(BaseModel):
    """Information about a single run within a session."""

    run_id: str
    started_at: datetime
    completed_at: datetime | None = None
    status: SessionStatus = SessionStatus.running
    accumulated_output: str = ""
    accumulated_stderr: str = ""
    return_code: int | None = None
    message: str = ""


class SessionInfo(BaseModel):
    """Information about a Claude Code session."""

    session_id: str
    directory: str
    thread_id: str | None = None  # LangGraph thread for notifications
    created_at: datetime = Field(default_factory=datetime.now)
    current_run: RunInfo | None = None
    run_history: list[RunInfo] = Field(default_factory=list)

    @property
    def status(self) -> SessionStatus:
        """Get the current status of the session."""
        if self.current_run is not None:
            return self.current_run.status
        if self.run_history:
            return self.run_history[-1].status
        return SessionStatus.idle

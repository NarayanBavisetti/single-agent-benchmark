"""Normalized trace schema shared by every agent framework.

Each framework (Agno, LangGraph, LlamaIndex, CrewAI) reports what it is doing
in its own native event shape. To make the side-by-side comparison fair and to
let the UI render every agent identically, each agent adapter translates its
framework's native events into the ONE schema defined here: `TraceEvent`.

An agent's `run()` yields a stream of these as it works; the final event has
`kind == "verdict"` and carries the structured triage verdict.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

TraceKind = Literal["thought", "tool_call", "tool_result", "verdict"]


@dataclass
class TraceEvent:
    """A single normalized step in an agent's investigation.

    Fields:
        kind:        what this event is.
        tool_name:   for tool_call/tool_result, the tool invoked
                     (e.g. "get_file_commit_history").
        tool_input:  arguments the agent passed to the tool.
        tool_output: string result of the tool (may be truncated for display).
        text:        reasoning text (thought) or the final verdict summary.
        ts:          epoch timestamp when the event was produced.
        verdict:     ONLY set on kind == "verdict" — the structured verdict
                     payload (see agents/base.py Verdict) for the comparison
                     table. Kept separate so the six canonical fields above stay
                     exactly as specified.
    """

    kind: TraceKind
    tool_name: Optional[str] = None
    tool_input: Optional[dict] = None
    tool_output: Optional[str] = None
    text: Optional[str] = None
    ts: float = field(default_factory=time.time)
    verdict: Optional[dict] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --- convenience constructors -------------------------------------------------

def thought(text: str) -> TraceEvent:
    return TraceEvent(kind="thought", text=text)


def tool_call(name: str, tool_input: dict | None) -> TraceEvent:
    return TraceEvent(kind="tool_call", tool_name=name, tool_input=tool_input)


def tool_result(name: str, output: str) -> TraceEvent:
    return TraceEvent(kind="tool_result", tool_name=name, tool_output=output)


def verdict_event(summary: str, verdict: dict) -> TraceEvent:
    return TraceEvent(kind="verdict", text=summary, verdict=verdict)

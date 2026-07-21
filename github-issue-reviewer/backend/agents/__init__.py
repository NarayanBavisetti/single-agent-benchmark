"""Agent registry.

Maps a stable agent id (used by the API and UI) to its adapter class and the
adapter's source file. The file path is used to report each adapter's
lines-of-code in the comparison — a rough proxy for "how much glue did this
framework need."
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from github import Github

from .agno_agent import AgnoTriageAgent
from .crewai_agent import CrewAITriageAgent
from .langgraph_agent import LangGraphTriageAgent
from .llamaindex_agent import LlamaIndexTriageAgent

_HERE = os.path.dirname(__file__)


@dataclass
class AgentSpec:
    id: str
    framework: str
    adapter_file: str
    factory: Callable[[Github], object]
    implemented: bool


REGISTRY: dict[str, AgentSpec] = {
    "agno": AgentSpec(
        id="agno",
        framework="Agno",
        adapter_file=os.path.join(_HERE, "agno_agent.py"),
        factory=lambda client: AgnoTriageAgent(client),
        implemented=True,
    ),
    "langgraph": AgentSpec(
        id="langgraph",
        framework="LangGraph",
        adapter_file=os.path.join(_HERE, "langgraph_agent.py"),
        factory=lambda client: LangGraphTriageAgent(client),
        implemented=False,
    ),
    "llamaindex": AgentSpec(
        id="llamaindex",
        framework="LlamaIndex",
        adapter_file=os.path.join(_HERE, "llamaindex_agent.py"),
        factory=lambda client: LlamaIndexTriageAgent(client),
        implemented=False,
    ),
    "crewai": AgentSpec(
        id="crewai",
        framework="CrewAI",
        adapter_file=os.path.join(_HERE, "crewai_agent.py"),
        factory=lambda client: CrewAITriageAgent(client),
        implemented=False,
    ),
}


def adapter_loc(spec: AgentSpec) -> int:
    """Count non-blank, non-comment lines in an adapter file."""
    try:
        with open(spec.adapter_file, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return 0
    count = 0
    in_docstring = False
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        # crude triple-quote docstring skipping
        if line.count('"""') == 1 or line.count("'''") == 1:
            in_docstring = not in_docstring
            continue
        if in_docstring:
            continue
        if line.startswith('"""') and line.endswith('"""') and len(line) > 3:
            continue
        count += 1
    return count

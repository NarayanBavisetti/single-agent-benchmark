"""LangGraph adapter — STUB.

Implements the TriageAgent interface so the UI can list and run it, but returns
an 'unclear / not implemented' verdict. Fill this in after Agno is working:
build a LangGraph graph with the same six tools and translate LangGraph's
`stream()` events into the normalized TraceEvent schema.
"""
from .base import NotImplementedAgent


class LangGraphTriageAgent(NotImplementedAgent):
    name = "langgraph"
    framework = "LangGraph"

    def __init__(self, *args, **kwargs):
        # Accepts the same (client, ...) construction as the real agents so the
        # registry can build it uniformly.
        pass

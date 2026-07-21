"""LlamaIndex adapter — STUB.

Implements the TriageAgent interface so the UI can list and run it, but returns
an 'unclear / not implemented' verdict. Fill this in after Agno is working:
build a LlamaIndex FunctionAgent/AgentWorkflow with the same six tools and
translate its streamed events into the normalized TraceEvent schema.
"""
from .base import NotImplementedAgent


class LlamaIndexTriageAgent(NotImplementedAgent):
    name = "llamaindex"
    framework = "LlamaIndex"

    def __init__(self, *args, **kwargs):
        pass

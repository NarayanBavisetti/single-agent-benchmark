"""CrewAI adapter — STUB.

Implements the TriageAgent interface so the UI can list and run it, but returns
an 'unclear / not implemented' verdict. Fill this in after Agno is working:
build a CrewAI Agent/Crew with the same six tools and translate its step
callbacks / events into the normalized TraceEvent schema.
"""
from .base import NotImplementedAgent


class CrewAITriageAgent(NotImplementedAgent):
    name = "crewai"
    framework = "CrewAI"

    def __init__(self, *args, **kwargs):
        pass

"""The common contract every agent framework implements.

The whole benchmark rests on this: no matter which framework is underneath, an
agent is something that, given an issue and a repo, yields a stream of
normalized `TraceEvent`s and ends with a structured `Verdict`. The FastAPI
layer and the React UI treat all agents identically through this interface.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterator, Protocol, runtime_checkable

from trace import TraceEvent


@dataclass
class Verdict:
    """The triage conclusion every agent must return, in a uniform shape.

    `culprit_commit` is broken out from `root_cause` specifically so the UI can
    highlight which agents actually located the commit that introduced the bug
    versus those that only described the symptom.
    """

    real_bug: str = "unclear"          # "yes" | "no" | "unclear"
    severity: str = "unknown"          # "high" | "medium" | "low" | "unknown"
    component: str = ""                 # e.g. "app.list_users / db.get_user_role"
    root_cause: str = ""                # explanation, citing a SHA or file
    culprit_commit: str | None = None   # SHA of the introducing commit, if found
    related_issues: list[str] = field(default_factory=list)
    recommendation: str = ""
    confidence: str = "low"            # "high" | "medium" | "low"
    could_not_verify: str = ""          # what the agent was unable to confirm

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        """A human-readable one-block summary for the live timeline."""
        lines = [
            f"Real bug: {self.real_bug}",
            f"Severity: {self.severity}",
            f"Component: {self.component}",
            f"Root cause: {self.root_cause}",
        ]
        if self.culprit_commit:
            lines.append(f"Culprit commit: {self.culprit_commit}")
        if self.related_issues:
            lines.append(f"Related issues: {', '.join(self.related_issues)}")
        lines.append(f"Recommendation: {self.recommendation}")
        lines.append(f"Confidence: {self.confidence}")
        if self.could_not_verify:
            lines.append(f"Could not verify: {self.could_not_verify}")
        return "\n".join(lines)


@runtime_checkable
class TriageAgent(Protocol):
    """Every framework adapter implements this."""

    name: str

    def run(self, issue_text: str, repo: str) -> Iterator[TraceEvent]:
        """Investigate `issue_text` against `repo` (an 'owner/name' slug).

        Yields normalized TraceEvents as the agent works. The final yielded
        event MUST have kind == "verdict" and carry the structured verdict.
        """
        ...


class NotImplementedAgent:
    """Base for the stubbed frameworks.

    Implements the interface so the UI can list and 'run' it, but immediately
    returns an 'unclear' verdict explaining it is not wired up yet. This keeps
    the comparison table populated while the real implementation is pending.
    """

    name: str = "stub"
    framework: str = "unknown"

    def run(self, issue_text: str, repo: str) -> Iterator[TraceEvent]:
        from trace import thought, verdict_event

        yield thought(
            f"The {self.framework} adapter is not implemented yet. "
            f"Agno is implemented first; this framework is a stub behind the "
            f"same TriageAgent interface."
        )
        v = Verdict(
            real_bug="unclear",
            severity="unknown",
            component="",
            root_cause=f"{self.framework} adapter not implemented yet.",
            recommendation="Implement this adapter to produce a real verdict.",
            confidence="low",
            could_not_verify="everything — this agent did not investigate.",
        )
        yield verdict_event(f"[{self.framework}] not implemented yet", v.to_dict())

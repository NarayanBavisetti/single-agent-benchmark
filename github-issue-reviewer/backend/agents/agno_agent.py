"""Agno implementation of the triage agent — the fully-wired reference.

This is the one framework implemented end-to-end. It shows the core thesis of
the benchmark: the agent is handed a set of tools and DECIDES, based on what the
issue says and what each tool returns, which tool to call next. Nothing about
the order is scripted. If the issue hints at a regression ("was fast last
week"), the model chooses to pull commit history and diffs; for a different
issue it might never touch them.

The adapter's second job is translation: Agno emits its own native event
objects while streaming; here they are converted into the normalized
`TraceEvent` schema so the UI renders this agent exactly like every other.
"""
from __future__ import annotations

import json
import os
import re
from typing import Iterator

from agno.agent import Agent
from agno.models.openai import OpenAIChat
from agno.run.agent import (
    RunContentEvent,
    RunCompletedEvent,
    ToolCallCompletedEvent,
    ToolCallStartedEvent,
)
from github import Github

from .base import Verdict
from github_tools import RepoTools
from trace import TraceEvent, thought, tool_call, tool_result, verdict_event

DEFAULT_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o")

INSTRUCTIONS = """\
You are a senior software engineer doing incident triage on a GitHub issue.

You are given the issue text and a repository. Your job is to investigate the
codebase and history and decide whether this is a real bug, how bad it is, and
what actually causes it — backed by concrete evidence from the repo.

You have these tools:
- search_code(query): find where something lives in the source.
- read_file(path): read a file's contents.
- list_issues(state): see other issues (may reveal duplicates/related reports).
- read_issue(number): read a specific issue.
- get_file_commit_history(path): see the commits that changed a file
  (SHA, date, author, message).
- get_commit_diff(sha): see exactly what a specific commit changed.

Think like an investigator, not a script. Decide each next tool call based on
what you have learned so far. In particular: if the issue suggests the behavior
regressed (e.g. "used to be fast", "worked last week", a performance
complaint), do not stop at reading the current code — use get_file_commit_history
on the relevant file and get_commit_diff on the suspicious commit to find the
exact change that introduced the problem. Cite the commit SHA as evidence.

When you are confident, produce your final verdict. End your final message with
a fenced JSON code block (```json ... ```) containing EXACTLY these keys:
{
  "real_bug": "yes" | "no" | "unclear",
  "severity": "high" | "medium" | "low" | "unknown",
  "component": "the file/function at fault",
  "root_cause": "what causes it, citing a commit SHA or file as evidence",
  "culprit_commit": "the SHA of the commit that introduced it, or null",
  "related_issues": ["#12", ...],
  "recommendation": "how to fix it",
  "confidence": "high" | "medium" | "low",
  "could_not_verify": "anything you could not confirm"
}
Write a short paragraph of reasoning before the JSON block.
"""


class AgnoTriageAgent:
    """TriageAgent implemented on Agno 2.8."""

    name = "agno"
    framework = "Agno"

    def __init__(self, client: Github, model_id: str = DEFAULT_MODEL):
        if not os.environ.get("OPENAI_API_KEY"):
            raise RuntimeError(
                "OPENAI_API_KEY is not set — the Agno agent needs it to call the model."
            )
        self._client = client
        self._model_id = model_id

    def _build_agent(self, repo: str) -> Agent:
        tools = RepoTools(repo, self._client)

        # Wrap each RepoTools method as a plain function with a clean signature
        # and docstring so Agno can derive a good tool schema. Agno emits native
        # tool-call events for each of these, which run() translates below.
        def search_code(query: str) -> str:
            """Search the repository's source code for a string; returns file:line matches."""
            return tools.search_code(query)

        def read_file(path: str) -> str:
            """Read the full contents of a file in the repository."""
            return tools.read_file(path)

        def list_issues(state: str = "all") -> str:
            """List issues in the repo (state = open, closed, or all)."""
            return tools.list_issues(state)

        def read_issue(number: int) -> str:
            """Read the title and body of a specific issue by number."""
            return tools.read_issue(number)

        def get_file_commit_history(path: str) -> str:
            """List commits that changed a file (SHA, date, author, message). Use to find when/who introduced a change."""
            return tools.get_file_commit_history(path)

        def get_commit_diff(sha: str) -> str:
            """Show exactly what a specific commit changed (files + patch)."""
            return tools.get_commit_diff(sha)

        return Agent(
            name="agno-triage",
            model=OpenAIChat(id=self._model_id),
            tools=[
                search_code,
                read_file,
                list_issues,
                read_issue,
                get_file_commit_history,
                get_commit_diff,
            ],
            instructions=INSTRUCTIONS,
            tool_call_limit=12,          # a sane cap so a run can't loop forever
            debug_mode=False,            # (show_tool_calls was removed in Agno 2.x)
            markdown=False,
        )

    def run(self, issue_text: str, repo: str) -> Iterator[TraceEvent]:
        agent = self._build_agent(repo)
        prompt = (
            f"Repository: {repo}\n\n"
            f"GitHub issue to triage:\n\"\"\"\n{issue_text}\n\"\"\"\n\n"
            f"Investigate and return your verdict."
        )

        buffer = ""  # accumulates streamed reasoning text between tool calls
        final_text = ""

        for event in agent.run(prompt, stream=True, stream_events=True):
            if isinstance(event, RunContentEvent):
                if isinstance(event.content, str):
                    buffer += event.content

            elif isinstance(event, ToolCallStartedEvent):
                # The text streamed just before a tool call is the reasoning
                # that led to it — surface it as a thought.
                if buffer.strip():
                    yield thought(buffer.strip())
                    buffer = ""
                tool = event.tool
                if tool is not None:
                    yield tool_call(tool.tool_name, tool.tool_args or {})

            elif isinstance(event, ToolCallCompletedEvent):
                tool = event.tool
                if tool is not None:
                    yield tool_result(tool.tool_name, _short(str(tool.result)))

            elif isinstance(event, RunCompletedEvent):
                final_text = event.content if isinstance(event.content, str) else buffer

        # Everything after the last tool call is the final answer: prose + JSON.
        final_text = final_text or buffer
        reasoning, verdict = _split_reasoning_and_verdict(final_text)
        if reasoning:
            yield thought(reasoning)
        yield verdict_event(verdict.summary(), verdict.to_dict())


# --- helpers -----------------------------------------------------------------

_TOOL_RESULT_MAX = 1_200


def _short(text: str) -> str:
    if len(text) <= _TOOL_RESULT_MAX:
        return text
    return text[:_TOOL_RESULT_MAX] + f"\n... [+{len(text) - _TOOL_RESULT_MAX} chars]"


_JSON_BLOCK_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)
_ANY_OBJ_RE = re.compile(r"(\{.*\})", re.DOTALL)


def _split_reasoning_and_verdict(text: str) -> tuple[str, Verdict]:
    """Pull the fenced JSON verdict out of the final message; keep prose as reasoning."""
    raw_json = None
    reasoning = text

    m = _JSON_BLOCK_RE.search(text)
    if m:
        raw_json = m.group(1)
        reasoning = text[: m.start()].strip()
    else:
        m2 = _ANY_OBJ_RE.search(text)
        if m2:
            raw_json = m2.group(1)
            reasoning = text[: m2.start()].strip()

    if raw_json:
        try:
            data = json.loads(raw_json)
            return reasoning, _verdict_from_dict(data)
        except json.JSONDecodeError:
            pass

    # Fallback: the model didn't emit parseable JSON. Preserve its answer text.
    return "", Verdict(
        real_bug="unclear",
        root_cause=text.strip()[:800] or "No structured verdict was produced.",
        recommendation="Model did not return structured JSON; see reasoning.",
        confidence="low",
        could_not_verify="structured verdict fields",
    )


def _verdict_from_dict(data: dict) -> Verdict:
    related = data.get("related_issues") or []
    if isinstance(related, str):
        related = [related]
    culprit = data.get("culprit_commit")
    if isinstance(culprit, str) and culprit.strip().lower() in ("", "null", "none"):
        culprit = None
    return Verdict(
        real_bug=str(data.get("real_bug", "unclear")),
        severity=str(data.get("severity", "unknown")),
        component=str(data.get("component", "")),
        root_cause=str(data.get("root_cause", "")),
        culprit_commit=culprit,
        related_issues=[str(x) for x in related],
        recommendation=str(data.get("recommendation", "")),
        confidence=str(data.get("confidence", "low")),
        could_not_verify=str(data.get("could_not_verify", "")),
    )

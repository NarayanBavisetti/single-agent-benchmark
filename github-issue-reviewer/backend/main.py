"""FastAPI backend for the GitHub issue reviewer.

Endpoints:
- GET  /api/agents  -> list the available agent frameworks (for the UI).
- POST /api/review  -> parse an issue URL, fetch the issue, run the selected
                       agents concurrently, and stream every normalized
                       TraceEvent back over Server-Sent Events so the UI can
                       show each agent investigating live.

All secrets come from environment variables (OPENAI_API_KEY,
GITHUB_ACCESS_TOKEN). Nothing is hardcoded; missing keys fail loudly.
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
import time
from typing import Iterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

# Load backend/.env if python-dotenv is available (convenience; env still wins).
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except Exception:  # pragma: no cover - dotenv is optional
    pass

from agents import REGISTRY, adapter_loc
from github_client import fetch_issue, make_client

app = FastAPI(title="GitHub Issue Reviewer — Agent Benchmark")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # dev only
    allow_methods=["*"],
    allow_headers=["*"],
)


class ReviewRequest(BaseModel):
    issue_url: str = Field(..., description="Full GitHub issue URL")
    agents: list[str] = Field(default_factory=list, description="Agent ids to run")


@app.get("/api/agents")
def list_agents() -> dict:
    """Return the agent frameworks the UI can offer."""
    return {
        "agents": [
            {
                "id": spec.id,
                "framework": spec.framework,
                "implemented": spec.implemented,
                "lines_of_code": adapter_loc(spec),
            }
            for spec in REGISTRY.values()
        ]
    }


def _sse(obj: dict) -> dict:
    return {"data": json.dumps(obj)}


def _agent_worker(spec, issue_text: str, repo_slug: str, q: "queue.Queue") -> None:
    """Run one agent to completion in a thread, pushing events onto `q`.

    Each worker builds its OWN GitHub client so concurrent agents don't share a
    (non-thread-safe) requests session.
    """
    agent_id = spec.id
    start = time.time()
    tool_calls: list[str] = []
    verdict: dict | None = None
    error: str | None = None

    try:
        agent = spec.factory(make_client())
        events: Iterator = agent.run(issue_text, repo_slug)
        for ev in events:
            if ev.kind == "tool_call" and ev.tool_name:
                tool_calls.append(ev.tool_name)
            if ev.kind == "verdict":
                verdict = ev.verdict
            q.put({"type": "event", "agent": agent_id, "event": ev.to_dict()})
    except Exception as exc:  # surface any framework error to the UI
        error = f"{type(exc).__name__}: {exc}"
        q.put({"type": "error", "agent": agent_id, "message": error})

    wall = round(time.time() - start, 2)
    found_culprit = bool(verdict and verdict.get("culprit_commit"))
    q.put(
        {
            "type": "agent_done",
            "agent": agent_id,
            "metrics": {
                "framework": spec.framework,
                "implemented": spec.implemented,
                "tool_calls": tool_calls,
                "tool_call_count": len(tool_calls),
                "wall_time": wall,
                "lines_of_code": adapter_loc(spec),
                "found_culprit": found_culprit,
            },
            "verdict": verdict,
            "error": error,
        }
    )
    q.put({"type": "_worker_finished", "agent": agent_id})


@app.post("/api/review")
async def review(req: ReviewRequest):
    # --- validate selection -------------------------------------------------
    if not req.agents:
        raise HTTPException(400, "Select at least one agent to run.")
    unknown = [a for a in req.agents if a not in REGISTRY]
    if unknown:
        raise HTTPException(400, f"Unknown agent(s): {', '.join(unknown)}")

    specs = [REGISTRY[a] for a in req.agents]

    # --- fail fast on missing keys for implemented agents -------------------
    needs_openai = any(s.implemented for s in specs)
    if needs_openai and not os.environ.get("OPENAI_API_KEY"):
        raise HTTPException(
            400,
            "OPENAI_API_KEY is not set. Add it to the environment (or "
            "backend/.env) before running an implemented agent like Agno.",
        )

    # --- fetch the issue up front (clear error if the URL/repo is bad) ------
    try:
        issue = fetch_issue(req.issue_url, make_client())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(
            400,
            f"Could not fetch the issue: {type(exc).__name__}: {exc}. "
            f"If it's a private repo, set GITHUB_ACCESS_TOKEN.",
        )

    async def event_stream():
        q: "queue.Queue" = queue.Queue()

        yield _sse(
            {
                "type": "run_started",
                "issue": {
                    "repo": issue.ref.slug,
                    "number": issue.ref.number,
                    "title": issue.title,
                    "url": issue.url,
                },
                "agents": req.agents,
            }
        )

        threads = []
        for spec in specs:
            t = threading.Thread(
                target=_agent_worker,
                args=(spec, issue.issue_text, issue.ref.slug, q),
                daemon=True,
            )
            t.start()
            threads.append(t)

        remaining = len(specs)
        loop = asyncio.get_event_loop()
        while remaining > 0:
            msg = await loop.run_in_executor(None, q.get)
            if msg.get("type") == "_worker_finished":
                remaining -= 1
                continue
            yield _sse(msg)

        yield _sse({"type": "done"})

    return EventSourceResponse(event_stream())


@app.get("/")
def root() -> dict:
    return {"service": "github-issue-reviewer", "docs": "/docs"}

# Agents Benchmark

A small, honest benchmark that runs the **same GitHub-issue triage task** through
different agent frameworks (Agno, LangGraph, LlamaIndex, CrewAI) and shows them
investigating **side by side, live** — so you can compare how each framework
reasons, how many tool calls it takes, and how much glue code it needs.

## What's in here

| Folder | What it is |
|---|---|
| **`buggie-app/`** | A tiny Flask users API with **two bugs planted in its git history** (an N+1 slowdown and an off-by-one pagination overlap). This is the "repo under investigation." Ships its own demo UI. |
| **`github-issue-reviewer/backend/`** | FastAPI service that fetches a GitHub issue, hands it to the selected agents, and streams every step back as normalized events. |
| **`github-issue-reviewer/frontend/`** | Static SPA — pick agents, paste an issue URL, watch each agent work in real time. |

## The agent and what it does

Given an **issue** and a **repo**, an agent must investigate and return a
structured **verdict**: is it a real bug, how severe, which component, the root
cause, and — crucially — **the exact commit that introduced it**.

Every agent is handed the **same six read-only tools** and *decides on its own*
which to call and in what order (this is the whole point — it's not a fixed
script):

`search_code` · `read_file` · `list_issues` · `read_issue` · `get_file_commit_history` · `get_commit_diff`

The prompt nudges it to think like an investigator: if the issue smells like a
regression ("used to be fast"), don't just read the current code — walk the file
history and diff the suspicious commit, then cite the SHA as evidence.

Whatever framework is underneath, each adapter implements one interface
(`TriageAgent.run() → stream of TraceEvent → final Verdict`), so the API and UI
treat them **identically**. Only **Agno** is implemented today; LangGraph,
LlamaIndex, and CrewAI are stubs behind the same interface (they show up in the
comparison but return an "unclear / not implemented" verdict).

## Orchestration

```mermaid
flowchart TD
    U["User<br/>(frontend SPA)"] -->|"POST /api/review<br/>{issue_url, agents[]}"| API["FastAPI backend<br/>main.py"]
    API -->|fetch issue| GH[("GitHub API")]
    API -->|"one thread per selected agent"| W1 & W2 & W3

    subgraph Agents["Agent workers (concurrent, same interface)"]
        W1["Agno agent ✅"]
        W2["LangGraph (stub)"]
        W3["LlamaIndex / CrewAI (stub)"]
    end

    W1 -->|picks tools, loops| TOOLS["6 repo tools<br/>search_code · read_file<br/>list_issues · read_issue<br/>get_file_commit_history · get_commit_diff"]
    TOOLS --> GH

    W1 & W2 & W3 -->|normalized TraceEvents| Q(["shared queue"])
    Q -->|"Server-Sent Events"| API
    API -->|"live stream: thoughts,<br/>tool calls, final verdict + metrics"| U
```

**Flow:** the backend fetches the issue once, then spawns **one thread per
selected agent** (each with its own GitHub client). As every agent thinks and
calls tools, it emits framework-native events that its adapter translates into a
single normalized `TraceEvent` schema. All workers push onto one queue, which the
backend relays to the browser over **SSE** — so multiple agents render their
investigation, tool-call counts, wall time, and verdict in parallel.

## Run it

**1 — the repo under investigation (buggie-app):**

```bash
cd buggie-app
source .venv/bin/activate
pip install -r requirements.txt      # first time
python app.py                        # http://localhost:5001
```

**2 — the reviewer backend:**

```bash
cd github-issue-reviewer/backend
source .venv/bin/activate
pip install -r requirements.txt      # first time
cp .env.example .env                 # then add OPENAI_API_KEY=sk-...
uvicorn main:app --reload --port 8000
```

**3 — the reviewer frontend:**

```bash
cd github-issue-reviewer/frontend
python3 -m http.server 5173
# open http://localhost:5173
# if the backend isn't on :8000, pass ?api=http://localhost:<port>
```

Then pick an agent, paste a GitHub issue URL, and hit **Run Review**.

> An `OPENAI_API_KEY` is required to run the (implemented) Agno agent. The page
> lists agents without a key — you only need it to actually run a review.
